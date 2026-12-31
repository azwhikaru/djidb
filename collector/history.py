"""Incremental historical module build scanner via /getfile/downpath."""

from __future__ import annotations

from dataclasses import dataclass
import sys
import time
from typing import Protocol

from . import dji_client
from .db import FirmwareDB
from .products import DJI_PRODUCTS, DJI_PRODUCT_BY_ID


class DownpathPoolProtocol(Protocol):
    def run_batch(
        self, pairs: list[tuple[str, str]]
    ) -> tuple[list[tuple[str, str]], int]: ...


@dataclass(frozen=True)
class HistoryStats:
    pairs_checked: int
    pairs_scanned: int
    pairs_skipped_cached: int
    blocks_scanned: int
    new_builds: int
    errors: int
    elapsed_sec: float
    waf_aborted: bool = False


def sync_historical_modules(
    db: FirmwareDB,
    *,
    product_ids: list[str] | None = None,
    workers: int = 48,
    limit: int = 0,
    force: bool = False,
    secret: bytes | None = None,
    pool: DownpathPoolProtocol | None = None,
) -> HistoryStats:
    """Discover earlier historical module builds incrementally with block-level caching."""
    t0 = time.monotonic()
    sec = dji_client.get_secret() if secret is None else secret

    normalized_ids: list[str] | None = None
    if product_ids:
        normalized_ids = [
            DJI_PRODUCT_BY_ID[pid.strip().lower()].product_id
            for pid in product_ids
            if pid.strip().lower() in DJI_PRODUCT_BY_ID
        ]

    # Keep product metadata (e.g. pre-release names) fresh in SQLite
    db.seed_products(DJI_PRODUCTS)

    # Seed every release module into historical_modules first
    db.seed_historical_from_releases(normalized_ids)
    merged_pairs: dict[tuple[str, str], str] = {}
    release_pids: set[str] = set()
    for pid, mid, mname in db.get_distinct_product_modules(normalized_ids):
        merged_pairs[(pid, mid)] = mname
        release_pids.add(pid)
    target_products = (
        [DJI_PRODUCT_BY_ID[pid] for pid in normalized_ids]
        if normalized_ids is not None
        else list(DJI_PRODUCTS)
    )
    for prod in target_products:
        for mid, mname in prod.seed_modules:
            key = (prod.product_id, mid)
            if key not in merged_pairs or not merged_pairs[key]:
                merged_pairs[key] = mname
    catalog_rank = {p.product_id: idx for idx, p in enumerate(DJI_PRODUCTS)}
    pairs = [
        (pid, mid, mname)
        for (pid, mid), mname in sorted(
            merged_pairs.items(),
            key=lambda kv: (
                0 if kv[0][0] not in release_pids else 1,
                catalog_rank.get(kv[0][0], len(catalog_rank)),
                kv[0][0],
                kv[0][1],
            ),
        )
    ]
    if not pairs:
        return HistoryStats(
            pairs_checked=0,
            pairs_scanned=0,
            pairs_skipped_cached=0,
            blocks_scanned=0,
            new_builds=0,
            errors=0,
            elapsed_sec=time.monotonic() - t0,
        )

    owns_pool = pool is None
    active_pool: DownpathPoolProtocol
    if pool is None:
        p = dji_client.PersistentDownpathPool(max_workers=workers)
        p.start()
        active_pool = p
    else:
        active_pool = pool

    pairs_scanned = 0
    pairs_skipped_cached = 0
    blocks_scanned = 0
    new_builds = 0
    errors = 0
    waf_aborted = False

    try:
        # Phase A: fast latest check (1 request per distinct (product_id, module_id))
        print(
            f"[history] phase A: checking latest builds for {len(pairs)} module pairs "
            f"(workers={workers})..."
        )
        name_by_pair = {(pid, mid): mname for pid, mid, mname in pairs}
        latest_reqs = [
            (
                f"{pid}\t{mid}",
                dji_client.prepare_downpath_path(sec, pid, mid, ""),
            )
            for pid, mid, _ in pairs
        ]
        try:
            latest_hits, latest_errs = active_pool.run_batch(latest_reqs)
        except dji_client.WAFBlockedError as exc:
            errors += 1
            waf_aborted = True
            print(
                f"[history] WAF challenge detected in phase A ({exc}); stopping cleanly with progress saved",
                file=sys.stderr,
            )
            elapsed = time.monotonic() - t0
            return HistoryStats(
                pairs_checked=len(pairs),
                pairs_scanned=0,
                pairs_skipped_cached=0,
                blocks_scanned=0,
                new_builds=0,
                errors=errors,
                elapsed_sec=elapsed,
                waf_aborted=True,
            )
        errors += latest_errs

        latest_info: dict[tuple[str, str], tuple[str, str]] = {}
        phase_a_rows: list[tuple[str, str, str, str, str, str, str]] = []
        for composite_key, fname in latest_hits:
            pid, mid = composite_key.split("\t", 1)
            mv = dji_client.extract_version_from_filename(fname)
            if mv:
                latest_info[(pid, mid)] = (mv, fname)
                bdate, ar_tag = dji_client.parse_filename_metadata(fname)
                phase_a_rows.append(
                    (pid, mid, mv, name_by_pair.get((pid, mid), ""), bdate, ar_tag, fname)
                )
        if phase_a_rows:
            existing_by_pair: dict[tuple[str, str], set[str]] = {}
            for row in phase_a_rows:
                key = (row[0], row[1])
                if key not in existing_by_pair:
                    existing_by_pair[key] = db.count_existing_historical_keys(row[0], row[1])
                if row[2] not in existing_by_pair[key]:
                    new_builds += 1
                    existing_by_pair[key].add(row[2])
            db.upsert_historical_modules(phase_a_rows)
            db.commit()

        # Phase B: incremental block-level scan
        print(f"[history] phase B: scanning historical blocks (limit={limit or 'all'})...")
        for idx, (pid, mid, mname) in enumerate(pairs, start=1):
            latest_mv = latest_info.get((pid, mid), ("", ""))[0]
            state = db.get_module_scan_state(pid, mid)
            seeds = db.get_seed_versions(pid, mid)
            if latest_mv and latest_mv not in seeds:
                seeds.append(latest_mv)

            cached_blocks = set() if force else db.get_scanned_blocks(pid, mid)
            seed_blocks = {
                (vt[0], vt[1], vt[2])
                for s in seeds
                if (vt := dji_client.parse_version_tuple(s)) is not None
            }

            is_already_scanned = bool(state and state.get("scanned") == 1)
            prev_latest = str(state.get("latest_version", "")) if state else ""

            if (
                not force
                and is_already_scanned
                and (not latest_mv or latest_mv == prev_latest)
                and seed_blocks.issubset(cached_blocks)
            ):
                db.set_module_scan_state(pid, mid, latest_mv or prev_latest, 1)
                db.commit()
                pairs_skipped_cached += 1
                continue

            if limit > 0 and pairs_scanned >= limit:
                continue

            # Build branch boundaries from seeds
            branch_max_cc: dict[tuple[int, int], int] = {}
            branch_min_seed_cc: dict[tuple[int, int], int] = {}
            for s in seeds:
                vt = dji_client.parse_version_tuple(s)
                if vt is None:
                    continue
                br = (vt[0], vt[1])
                branch_max_cc[br] = max(branch_max_cc.get(br, vt[2]), vt[2])
                branch_min_seed_cc[br] = min(branch_min_seed_cc.get(br, vt[2]), vt[2])

            if not branch_max_cc:
                db.set_module_scan_state(pid, mid, latest_mv, 1)
                db.commit()
                pairs_skipped_cached += 1
                continue

            existing_versions = db.count_existing_historical_keys(pid, mid)
            collected_rows: list[tuple[str, str, str, str, str, str, str]] = []
            new_block_records: list[tuple[int, int, int, int]] = []
            local_scanned: set[tuple[int, int, int]] = set(cached_blocks)
            pair_new_count = 0
            pair_blocks = 0

            def scan_block(
                aa: int, bb: int, cc: int, *, allow_rescan: bool = False
            ) -> list[tuple[str, str]]:
                nonlocal blocks_scanned, pair_blocks, errors, pair_new_count, new_builds
                bkey = (aa, bb, cc)
                if not allow_rescan and bkey in local_scanned:
                    return []
                local_scanned.add(bkey)
                vers = [f"{aa:02d}.{bb:02d}.{cc:02d}.{dd:02d}" for dd in range(100)]
                req_pairs = dji_client.prepare_downpath_batch(sec, pid, mid, vers)
                hits, errs = active_pool.run_batch(req_pairs)
                errors += errs
                blocks_scanned += 1
                pair_blocks += 1
                new_block_records.append((aa, bb, cc, len(hits)))
                for mv, fname in hits:
                    bdate, ar_tag = dji_client.parse_filename_metadata(fname)
                    collected_rows.append((pid, mid, mv, mname, bdate, ar_tag, fname))
                    if mv not in existing_versions:
                        existing_versions.add(mv)
                        pair_new_count += 1
                        new_builds += 1
                return hits

            # Delta update when an already-scanned pair gets a newer latest_version
            try:
                if not force and is_already_scanned:
                    latest_vt = dji_client.parse_version_tuple(latest_mv) if latest_mv else None
                    prev_vt = dji_client.parse_version_tuple(prev_latest) if prev_latest else None

                    # Re-probe previous frontier cc if latest grew inside the same (aa, bb)
                    if prev_vt is not None and latest_vt is not None and latest_vt[:2] == prev_vt[:2]:
                        p_aa, p_bb, p_cc = prev_vt[0], prev_vt[1], prev_vt[2]
                        scan_block(p_aa, p_bb, p_cc, allow_rescan=True)
                        for cc in range(latest_vt[2], p_cc, -1):
                            scan_block(p_aa, p_bb, cc)
                    else:
                        for aa, bb in sorted(branch_max_cc.keys(), reverse=True):
                            max_cc = branch_max_cc[(aa, bb)]
                            min_seed = branch_min_seed_cc[(aa, bb)]
                            # Scan any new cc blocks above what's already cached
                            for cc in range(max_cc, -1, -1):
                                if (aa, bb, cc) in local_scanned:
                                    if cc < min_seed:
                                        break
                                    continue
                                scan_block(aa, bb, cc)
                else:
                    # Full scan (or forced re-scan) matching reference algorithm
                    primary_branch = max(branch_max_cc.keys())
                    for aa, bb in sorted(branch_max_cc.keys(), reverse=True):
                        max_cc = branch_max_cc[(aa, bb)]
                        min_seed = branch_min_seed_cc[(aa, bb)]
                        empty_streak = 0
                        for cc in range(max_cc, -1, -1):
                            already = (aa, bb, cc) in local_scanned
                            if already:
                                continue
                            hits = scan_block(aa, bb, cc)
                            if hits:
                                empty_streak = 0
                            elif cc < min_seed:
                                empty_streak += 1
                                if empty_streak >= 4:
                                    break

                    p_aa, p_bb = primary_branch
                    if p_bb > 0 and (p_aa, p_bb - 1) not in branch_max_cc:
                        prev_bb = p_bb - 1
                        sentinels = (1, 2, 5, 8, 10, 15, 20, 30, 50)
                        probe_vers = [
                            f"{p_aa:02d}.{prev_bb:02d}.{cc:02d}.{dd:02d}"
                            for cc in range(0, 26)
                            for dd in sentinels
                        ]
                        probe_pairs = dji_client.prepare_downpath_batch(sec, pid, mid, probe_vers)
                        probe_hits, probe_errs = active_pool.run_batch(probe_pairs)
                        errors += probe_errs
                        target_ccs: set[int] = set()
                        for mv, fname in probe_hits:
                            vt = dji_client.parse_version_tuple(mv)
                            if vt is not None:
                                target_ccs.add(vt[2])
                                if vt[2] > 0:
                                    target_ccs.add(vt[2] - 1)
                                if vt[2] < 99:
                                    target_ccs.add(vt[2] + 1)
                            bdate, ar_tag = dji_client.parse_filename_metadata(fname)
                            collected_rows.append((pid, mid, mv, mname, bdate, ar_tag, fname))
                            if mv not in existing_versions:
                                existing_versions.add(mv)
                                pair_new_count += 1
                                new_builds += 1
                        for cc in sorted(target_ccs, reverse=True):
                            scan_block(p_aa, prev_bb, cc)
            except dji_client.WAFBlockedError as exc:
                errors += 1
                waf_aborted = True
                if collected_rows:
                    db.upsert_historical_modules(collected_rows)
                if new_block_records:
                    db.record_scanned_blocks(pid, mid, new_block_records)
                db.commit()
                print(
                    f"[history] WAF challenge detected ({exc}); stopping cleanly with progress saved",
                    file=sys.stderr,
                )
                break

            if collected_rows:
                db.upsert_historical_modules(collected_rows)
            if new_block_records:
                db.record_scanned_blocks(pid, mid, new_block_records)
            db.set_module_scan_state(pid, mid, latest_mv or prev_latest, 1)
            db.commit()
            pairs_scanned += 1
            if pair_blocks > 0 or pair_new_count > 0 or pairs_scanned % 25 == 0:
                print(
                    f"[history] [{idx}/{len(pairs)}] {pid} {mid} ({mname}): "
                    f"+{pair_new_count} builds, {pair_blocks} blocks (scanned={pairs_scanned})",
                    file=sys.stdout,
                )
    finally:
        if owns_pool and hasattr(active_pool, "close"):
            active_pool.close()

    elapsed = time.monotonic() - t0
    stats = HistoryStats(
        pairs_checked=len(pairs),
        pairs_scanned=pairs_scanned,
        pairs_skipped_cached=pairs_skipped_cached,
        blocks_scanned=blocks_scanned,
        new_builds=new_builds,
        errors=errors,
        elapsed_sec=elapsed,
        waf_aborted=waf_aborted,
    )
    print(
        f"[history] done in {elapsed:.1f}s | pairs={stats.pairs_checked} "
        f"scanned={stats.pairs_scanned} cached={stats.pairs_skipped_cached} "
        f"blocks={stats.blocks_scanned} new_builds={stats.new_builds} errors={stats.errors} "
        f"waf_aborted={stats.waf_aborted}"
    )
    return stats

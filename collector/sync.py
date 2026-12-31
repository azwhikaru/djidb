"""Incremental multi-phase sync engine backed by local SQLite cache."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import sys
import time
from typing import Any, Protocol

from . import dji_client
from .db import FirmwareDB
from .products import DJI_PRODUCTS, DJI_PRODUCT_BY_ID


class SyncClient(Protocol):
    def fetch_release_list(
        self, product_id: str, *, lan: str = "zh_cn", secret: bytes | None = None
    ) -> list[dji_client.RemoteRelease] | None: ...

    def fetch_manifest(
        self, product_id: str, product_version: str, *, secret: bytes | None = None
    ) -> dji_client.ParsedManifest: ...


class _DefaultClient:
    def fetch_release_list(
        self, product_id: str, *, lan: str = "zh_cn", secret: bytes | None = None
    ) -> list[dji_client.RemoteRelease] | None:
        return dji_client.fetch_release_list(product_id, lan=lan, secret=secret)

    def fetch_manifest(
        self, product_id: str, product_version: str, *, secret: bytes | None = None
    ) -> dji_client.ParsedManifest:
        return dji_client.fetch_manifest(product_id, product_version, secret=secret)


@dataclass(frozen=True)
class SyncStats:
    products_checked: int
    products_with_releases: int
    new_releases: int
    updated_notes: int
    manifests_fetched: int
    lang_fetches: int
    errors: int
    elapsed_sec: float


def sync_all(
    db: FirmwareDB,
    *,
    product_ids: list[str] | None = None,
    workers: int = 8,
    force_manifests: bool = False,
    force_notes: bool = False,
    secret: bytes | None = None,
    client: SyncClient | None = None,
) -> SyncStats:
    """Incrementally sync DJI firmware releases, notes, and manifests into SQLite."""
    t0 = time.monotonic()
    sec = dji_client.get_secret() if secret is None else secret
    api: SyncClient = _DefaultClient() if client is None else client
    max_workers = max(1, workers)

    db.seed_products(DJI_PRODUCTS)
    if product_ids:
        target_ids = [
            DJI_PRODUCT_BY_ID[pid.strip().lower()].product_id
            for pid in product_ids
            if pid.strip().lower() in DJI_PRODUCT_BY_ID
        ]
        unknown = [
            pid.strip()
            for pid in product_ids
            if pid.strip() and pid.strip().lower() not in DJI_PRODUCT_BY_ID
        ]
        if unknown:
            print(f"[sync] skipping unknown product IDs: {', '.join(unknown)}", file=sys.stderr)
    else:
        target_ids = [p.product_id for p in DJI_PRODUCTS]

    errors = 0
    new_releases = 0
    updated_notes = 0
    manifests_fetched = 0
    lang_fetches = 0
    products_with_releases = 0

    # Phase 1: concurrently query zh_cn release lists
    print(f"[sync] phase 1: checking {len(target_ids)} products (workers={max_workers})...")
    zh_results: dict[str, list[dji_client.RemoteRelease] | None] = {}
    waf_abort = False
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {
            pool.submit(api.fetch_release_list, pid, lan="zh_cn", secret=sec): pid
            for pid in target_ids
        }
        for fut in as_completed(future_map):
            pid = future_map[fut]
            try:
                zh_results[pid] = fut.result()
            except dji_client.WAFBlockedError as exc:
                errors += 1
                if not waf_abort:
                    waf_abort = True
                    print(f"[sync] WAF challenge detected ({exc}); stopping cleanly", file=sys.stderr)
                for pending_fut in future_map:
                    pending_fut.cancel()
                break
            except Exception as exc:
                errors += 1
                db.update_product_status(pid, "error")
                print(f"[sync] list error for {pid}: {exc}", file=sys.stderr)

    if waf_abort:
        elapsed = time.monotonic() - t0
        print(f"[sync] aborted early due to WAF in {elapsed:.1f}s (existing DB untouched)")
        return SyncStats(
            products_checked=len(zh_results),
            products_with_releases=0,
            new_releases=0,
            updated_notes=0,
            manifests_fetched=0,
            lang_fetches=0,
            errors=errors,
            elapsed_sec=elapsed,
        )

    # Diff against cached SQLite state
    lang_needed_by_product: dict[str, set[str]] = {}
    manifest_tasks: list[tuple[str, str]] = []

    for pid in target_ids:
        if pid not in zh_results:
            continue
        releases = zh_results[pid]
        prod_meta = DJI_PRODUCT_BY_ID.get(pid.lower())
        seed_versions = prod_meta.seed_versions if prod_meta is not None else ()

        # Merge seeded official manifest versions (for products absent from /getfile/getallfile)
        if seed_versions:
            merged = list(releases) if releases is not None else []
            seen_vers = {r.product_version for r in merged}
            for sver, sdate in seed_versions:
                if sver not in seen_vers:
                    merged.append(
                        dji_client.RemoteRelease(
                            product_version=sver,
                            released_time=sdate,
                            flow="formal",
                            release_note="",
                        )
                    )
                    seen_vers.add(sver)
            releases = merged

        if releases is None:
            db.update_product_status(pid, "empty")
            continue

        db.update_product_status(pid, "ok")
        if releases:
            products_with_releases += 1

        existing_map = db.get_existing_releases(pid)
        versions_needing_notes: set[str] = set()

        for rel in releases:
            prev = existing_map.get(rel.product_version)
            if prev is None:
                new_releases += 1
                versions_needing_notes.add(rel.product_version)
                manifest_tasks.append((pid, rel.product_version))
                db.upsert_release_meta(
                    product_id=pid,
                    product_version=rel.product_version,
                    released_time=rel.released_time,
                    flow=rel.flow,
                    note_zh_cn=rel.release_note,
                    notes_fetched=0,
                )
            else:
                zh_changed = (
                    rel.release_note != "" and rel.release_note != prev["note_zh_cn"]
                )
                if force_notes or not prev["notes_fetched"] or zh_changed:
                    versions_needing_notes.add(rel.product_version)
                    updated_notes += 1
                if force_manifests or not prev["manifest_fetched"]:
                    manifest_tasks.append((pid, rel.product_version))
                db.upsert_release_meta(
                    product_id=pid,
                    product_version=rel.product_version,
                    released_time=rel.released_time,
                    flow=rel.flow,
                    note_zh_cn=rel.release_note,
                )

        if versions_needing_notes:
            lang_needed_by_product[pid] = versions_needing_notes

    db.commit()

    # Phase 2: fetch en/ja release notes ONLY for products needing note updates
    lang_tasks: list[tuple[str, str]] = [
        (pid, lan)
        for pid in sorted(lang_needed_by_product.keys())
        for lan in ("en", "ja")
    ]
    if lang_tasks:
        print(
            f"[sync] phase 2: fetching {len(lang_tasks)} localized note lists "
            f"for {len(lang_needed_by_product)} products..."
        )
        lang_results: dict[tuple[str, str], dict[str, str]] = {}
        lang_failed_products: set[str] = set()
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map2 = {
                pool.submit(api.fetch_release_list, pid, lan=lan, secret=sec): (pid, lan)
                for pid, lan in lang_tasks
            }
            for fut in as_completed(future_map2):
                pid, lan = future_map2[fut]
                lang_fetches += 1
                try:
                    items = fut.result()
                    if items is not None:
                        lang_results[(pid, lan)] = {
                            it.product_version: it.release_note for it in items
                        }
                except Exception as exc:
                    errors += 1
                    lang_failed_products.add(pid)
                    print(f"[sync] {lan} note error for {pid}: {exc}", file=sys.stderr)

        for pid, versions in lang_needed_by_product.items():
            en_map = lang_results.get((pid, "en"), {})
            ja_map = lang_results.get((pid, "ja"), {})
            both_ok = pid not in lang_failed_products
            for pver in versions:
                note_en = en_map.get(pver) if (pid, "en") in lang_results else None
                note_ja = ja_map.get(pver) if (pid, "ja") in lang_results else None
                db.upsert_release_meta(
                    product_id=pid,
                    product_version=pver,
                    released_time="",
                    flow="",
                    note_zh_cn="",
                    note_en=note_en,
                    note_ja=note_ja,
                    notes_fetched=1 if both_ok else 0,
                )
        db.commit()
    else:
        print("[sync] phase 2: 0 localized note updates needed (all cached)")

    # Phase 3: fetch manifests ONLY for uncached releases
    # Deduplicate while preserving order
    unique_manifest_tasks = list(dict.fromkeys(manifest_tasks))
    if unique_manifest_tasks:
        print(f"[sync] phase 3: fetching {len(unique_manifest_tasks)} manifests...")
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map3: dict[Any, tuple[str, str]] = {
                pool.submit(api.fetch_manifest, pid, pver, secret=sec): (pid, pver)
                for pid, pver in unique_manifest_tasks
            }
            done_count = 0
            for fut in as_completed(future_map3):
                pid, pver = future_map3[fut]
                done_count += 1
                try:
                    manifest = fut.result()
                    db.save_manifest(pid, pver, manifest)
                    manifests_fetched += 1
                except Exception as exc:
                    errors += 1
                    print(f"[sync] manifest error for {pid} {pver}: {exc}", file=sys.stderr)
                if done_count % 50 == 0 or done_count == len(unique_manifest_tasks):
                    db.commit()
                    print(f"[sync] manifests {done_count}/{len(unique_manifest_tasks)}")
        db.commit()
    else:
        print("[sync] phase 3: 0 manifests needed (all cached)")

    elapsed = time.monotonic() - t0
    stats = SyncStats(
        products_checked=len(target_ids),
        products_with_releases=products_with_releases,
        new_releases=new_releases,
        updated_notes=updated_notes,
        manifests_fetched=manifests_fetched,
        lang_fetches=lang_fetches,
        errors=errors,
        elapsed_sec=elapsed,
    )
    print(
        f"[sync] done in {elapsed:.1f}s | checked={stats.products_checked} "
        f"with_releases={stats.products_with_releases} new={stats.new_releases} "
        f"manifests={stats.manifests_fetched} lang_fetches={stats.lang_fetches} "
        f"errors={stats.errors}"
    )
    return stats

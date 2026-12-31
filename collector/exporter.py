"""Incremental static JSON exporter backed by content hashes in SQLite."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from . import dji_client
from .db import FirmwareDB, utc_now_iso
from .images import DEFAULT_PUBLIC_IMAGES_DIR
from .products import DJI_PRODUCTS, SERIES_ORDER

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXPORT_DIR = REPO_ROOT / "web" / "public" / "data"

_VER_NUM_RE = re.compile(r"\d+")
_AR_TAG_RE = re.compile(r"^ar(\d+)$", re.I)


@dataclass(frozen=True)
class ExportStats:
    total_products: int
    written_files: int
    skipped_files: int
    removed_files: int


def _version_sort_key(date_str: str, version: str) -> tuple[str, tuple[int, ...], str]:
    nums = tuple(int(m) for m in _VER_NUM_RE.findall(version))
    return (date_str or "", nums, version)


def _encode_enc_tuple(encrypted: int | None, enc_key: str) -> str:
    if encrypted is None:
        return ""
    if int(encrypted) == 0:
        return "0"
    return enc_key if enc_key else "1"


def _attach_encryption_fields(target: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    enc = row.get("encrypted")
    if enc is not None:
        is_enc = bool(enc)
        target["encrypted"] = is_enc
        enc_key = str(row.get("enc_key") or "")
        if is_enc and enc_key:
            target["encKey"] = enc_key
    return target


def _canonical_json_bytes(payload: Any) -> tuple[bytes, str]:
    compact = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(compact).hexdigest()
    return compact, digest


def _write_if_changed(
    db: FirmwareDB,
    target_key: str,
    file_path: Path,
    payload: Any,
    *,
    force: bool = False,
) -> bool:
    raw, digest = _canonical_json_bytes(payload)
    prev_hash = db.get_export_hash(target_key)
    if not force and prev_hash == digest and file_path.is_file():
        return False
    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = file_path.with_name(file_path.name + ".tmp")
    tmp_path.write_bytes(raw)
    tmp_path.replace(file_path)
    db.set_export_hash(target_key, digest)
    return True


def write_meta_timestamp(
    out_dir: Path | str,
    updated_at: str,
    *,
    also_sync_dist_dir: Path | str | None = None,
) -> None:
    """Write meta.json timestamp without affecting hash-based incremental rebuilds."""
    raw = json.dumps({"updatedAt": updated_at}, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    tmp = out_path / "meta.json.tmp"
    tmp.write_bytes(raw)
    tmp.replace(out_path / "meta.json")

    if also_sync_dist_dir is not None:
        dist_data = Path(also_sync_dist_dir)
        if dist_data.is_dir():
            dist_tmp = dist_data / "meta.json.tmp"
            dist_tmp.write_bytes(raw)
            dist_tmp.replace(dist_data / "meta.json")


def export_site(
    db: FirmwareDB,
    out_dir: Path | str = DEFAULT_EXPORT_DIR,
    *,
    force: bool = False,
    secret: bytes | None = None,
) -> ExportStats:
    """Export catalog, releases index, modules index, and per-product JSON files."""
    sec = dji_client.get_secret() if secret is None else secret
    out_path = Path(out_dir)
    products_dir = out_path / "products"
    products_dir.mkdir(parents=True, exist_ok=True)

    # Keep product metadata (names/series/aliases) in sync before exporting
    db.seed_products(DJI_PRODUCTS)

    # Ensure release modules are always represented in historical_modules
    db.seed_historical_from_releases()

    rows_by_id = {
        row["product_id"]: row for row in db.get_products_for_export()
    }
    hist_counts = db.get_historical_counts_by_product()
    ordered_products = [p for p in DJI_PRODUCTS if p.product_id in rows_by_id]

    written = 0
    skipped = 0
    total_releases = 0
    total_hist_modules = 0
    catalog_products: list[dict[str, Any]] = []
    active_series_set: set[str] = set()
    active_filenames: set[str] = set()

    for prod in ordered_products:
        row = rows_by_id[prod.product_id]
        aliases = json.loads(row["aliases_json"])
        release_rows = db.get_releases_for_product(prod.product_id)
        modules_by_ver = db.get_modules_for_product(prod.product_id)

        release_rows.sort(
            key=lambda r: _version_sort_key(r["released_time"], r["product_version"]),
            reverse=True,
        )

        export_releases: list[dict[str, Any]] = []
        for r in release_rows:
            pver = r["product_version"]
            mod_rows = modules_by_ver.get(pver, [])
            total_size = sum(int(m["size"]) for m in mod_rows)
            modules_payload = [
                _attach_encryption_fields(
                    {
                        "id": m["module_id"],
                        "name": m["name"],
                        "version": m["version"],
                        "size": int(m["size"]),
                        "filename": m["filename"],
                        "group": m["module_group"],
                        "downloadUrl": dji_client.build_module_download_url(
                            sec,
                            prod.product_id,
                            pver,
                            m["module_id"],
                            m["version"],
                            m["filename"],
                        ),
                    },
                    m,
                )
                for m in mod_rows
            ]
            notes: dict[str, str] = {}
            if r["note_zh_cn"]:
                notes["zh_cn"] = r["note_zh_cn"]
            if r["note_en"]:
                notes["en"] = r["note_en"]
            if r["note_ja"]:
                notes["ja"] = r["note_ja"]

            cfg_filename = r["cfg_filename"]
            cfg_download_url = (
                dji_client.build_manifest_download_url(sec, prod.product_id, pver)
                if cfg_filename
                else ""
            )

            export_releases.append(
                {
                    "version": pver,
                    "releasedTime": r["released_time"],
                    "totalSize": total_size,
                    "antirollback": r["antirollback"] or "",
                    "cfgFilename": cfg_filename,
                    "cfgDownloadUrl": cfg_download_url,
                    "notes": notes,
                    "modules": modules_payload,
                }
            )

        hist_rows = db.get_historical_modules_for_product(prod.product_id)
        hist_rows.sort(
            key=lambda h: _version_sort_key(h["build_date"], h["module_version"]),
            reverse=True,
        )
        export_hist = [
            _attach_encryption_fields(
                {
                    "moduleId": h["module_id"],
                    "moduleName": h["module_name"],
                    "version": h["module_version"],
                    "buildDate": h["build_date"],
                    "arTag": h["ar_tag"],
                    "filename": h["filename"],
                    "downloadUrl": dji_client.build_historical_module_download_url(
                        sec,
                        prod.product_id,
                        h["module_id"],
                        h["module_version"],
                        h["filename"],
                    ),
                },
                h,
            )
            for h in hist_rows
        ]

        if not export_releases and not export_hist:
            continue

        if export_releases:
            latest_version = export_releases[0]["version"]
            latest_date = export_releases[0]["releasedTime"]
            latest_arb = str(export_releases[0]["antirollback"] or "")
        else:
            latest_version = export_hist[0]["version"]
            latest_date = export_hist[0]["buildDate"]
            ar_match = _AR_TAG_RE.match(str(export_hist[0]["arTag"] or "").strip())
            latest_arb = ar_match.group(1) if ar_match else ""
        hist_count = len(export_hist) if export_hist else hist_counts.get(prod.product_id, 0)
        has_image = (DEFAULT_PUBLIC_IMAGES_DIR / f"{prod.product_id}.webp").is_file()
        total_releases += len(export_releases)
        total_hist_modules += hist_count
        active_series_set.add(prod.series)

        catalog_products.append(
            {
                "id": prod.product_id,
                "name": prod.name,
                "series": prod.series,
                "aliases": aliases,
                "releaseCount": len(export_releases),
                "historicalModuleCount": hist_count,
                "latestVersion": latest_version,
                "latestDate": latest_date,
                "latestArb": latest_arb,
                "hasImage": has_image,
            }
        )

        product_payload = {
            "id": prod.product_id,
            "name": prod.name,
            "series": prod.series,
            "aliases": aliases,
            "hasImage": has_image,
            "releases": export_releases,
            "historicalModules": export_hist,
        }
        fname = f"{prod.product_id}.json"
        active_filenames.add(fname)
        target_key = f"products/{fname}"
        if _write_if_changed(
            db, target_key, products_dir / fname, product_payload, force=force
        ):
            written += 1
        else:
            skipped += 1

    removed = 0
    for existing in products_dir.glob("*.json"):
        if existing.name not in active_filenames:
            existing.unlink(missing_ok=True)
            db.delete_export_hash(f"products/{existing.name}")
            removed += 1

    ordered_series = [s for s in SERIES_ORDER if s in active_series_set]

    # Global releases index
    all_releases = db.get_all_releases_index()
    all_releases.sort(
        key=lambda r: _version_sort_key(r["released_time"], r["product_version"]),
        reverse=True,
    )
    releases_payload = {
        "items": [
            {
                "productId": r["product_id"],
                "productName": r["product_name"],
                "series": r["series"],
                "version": r["product_version"],
                "releasedTime": r["released_time"],
                "moduleCount": int(r["module_count"]),
                "totalSize": int(r["total_size"]),
                "antirollback": r["antirollback"] or "",
            }
            for r in all_releases
        ]
    }
    if _write_if_changed(
        db, "releases.json", out_path / "releases.json", releases_payload, force=force
    ):
        written += 1
    else:
        skipped += 1

    # Compact global historical modules index (tuples with pre-computed signature)
    all_hist = db.get_all_historical_modules()
    all_hist.sort(
        key=lambda h: _version_sort_key(h["build_date"], h["module_version"]),
        reverse=True,
    )
    modules_items: list[list[str]] = [
        [
            h["product_id"],
            h["product_name"],
            h["series"],
            h["module_id"],
            h["module_name"],
            h["module_version"],
            h["build_date"],
            h["ar_tag"],
            h["filename"],
            dji_client.sign_md5(
                sec,
                h["product_id"],
                "01.00.0000",
                h["module_id"],
                h["module_version"],
                "",
            ),
            _encode_enc_tuple(h.get("encrypted"), str(h.get("enc_key") or "")),
        ]
        for h in all_hist
    ]
    modules_payload = {"items": modules_items}
    if _write_if_changed(
        db, "modules.json", out_path / "modules.json", modules_payload, force=force
    ):
        written += 1
    else:
        skipped += 1

    catalog_payload = {
        "totals": {
            "products": len(catalog_products),
            "series": len(ordered_series),
            "releases": total_releases,
            "historicalModules": total_hist_modules,
        },
        "series": ordered_series,
        "products": catalog_products,
    }
    if _write_if_changed(
        db, "catalog.json", out_path / "catalog.json", catalog_payload, force=force
    ):
        written += 1
    else:
        skipped += 1

    db.commit()

    summary = db.get_status_summary()
    last_run = summary.get("last_run") or {}
    updated_at = str(last_run.get("finished_at") or utc_now_iso())
    write_meta_timestamp(out_path, updated_at)

    stats = ExportStats(
        total_products=len(catalog_products),
        written_files=written,
        skipped_files=skipped,
        removed_files=removed,
    )
    print(
        f"[export] products={stats.total_products} releases={total_releases} "
        f"modules={total_hist_modules} written={stats.written_files} "
        f"skipped={stats.skipped_files} removed={stats.removed_files}"
    )
    return stats

"""CLI entrypoint: python -m collector {sync,scan-history,export,run,status}."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from .db import DEFAULT_DB_PATH, FirmwareDB, utc_now_iso
from .discover import discover_products
from .encryption import scan_module_encryption
from .exporter import DEFAULT_EXPORT_DIR, export_site, write_meta_timestamp
from .history import sync_historical_modules
from .images import sync_product_images
from .sync import sync_all

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
DIST_INDEX = WEB_DIR / "dist" / "index.html"


def _parse_product_list(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    items = [part.strip() for part in raw.split(",") if part.strip()]
    return items or None


def _run_vite_build() -> None:
    npm_exe = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm_exe:
        raise RuntimeError("npm not found in PATH")
    print("[build] running npm run build in web/...")
    proc = subprocess.run([npm_exe, "run", "build"], cwd=str(WEB_DIR), check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"npm run build failed with exit code {proc.returncode}")
    print("[build] done")


def cmd_sync(args: argparse.Namespace) -> int:
    pids = _parse_product_list(args.products)
    with FirmwareDB(args.db) as db:
        sync_all(
            db,
            product_ids=pids,
            workers=args.workers,
            force_manifests=args.force_manifests,
            force_notes=args.force_notes,
        )
        if not args.skip_history:
            sync_historical_modules(
                db,
                product_ids=pids,
                workers=args.history_workers,
                limit=args.history_limit,
                force=args.force_history,
            )
        if not args.skip_encryption:
            scan_module_encryption(
                db,
                scope=args.encryption_scope,
                product_ids=pids,
                workers=args.encryption_workers,
                limit=args.encryption_limit,
                force=args.force_encryption,
            )
    return 0


def cmd_scan_history(args: argparse.Namespace) -> int:
    with FirmwareDB(args.db) as db:
        sync_historical_modules(
            db,
            product_ids=_parse_product_list(args.products),
            workers=args.workers,
            limit=args.limit,
            force=args.force,
        )
    return 0


def cmd_scan_encryption(args: argparse.Namespace) -> int:
    with FirmwareDB(args.db) as db:
        scan_module_encryption(
            db,
            scope=args.scope,
            product_ids=_parse_product_list(args.products),
            workers=args.workers,
            limit=args.limit,
            force=args.force,
        )
    return 0


def cmd_sync_images(args: argparse.Namespace) -> int:
    with FirmwareDB(args.db) as db:
        sync_product_images(db, workers=args.workers, force=args.force)
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    result = discover_products(peek_zips=args.peek_zips)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    with FirmwareDB(args.db) as db:
        export_site(db, args.out, force=args.force)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    started_at = utc_now_iso()
    pids = _parse_product_list(args.products)
    with FirmwareDB(args.db) as db:
        sync_stats = sync_all(
            db,
            product_ids=pids,
            workers=args.workers,
            force_manifests=args.force_manifests,
            force_notes=args.force_notes,
        )
        total_errors = sync_stats.errors
        if not args.skip_history:
            hist_stats = sync_historical_modules(
                db,
                product_ids=pids,
                workers=args.history_workers,
                limit=args.history_limit,
                force=args.force_history,
            )
            total_errors += hist_stats.errors
        if not args.skip_encryption:
            enc_stats = scan_module_encryption(
                db,
                scope=args.encryption_scope,
                product_ids=pids,
                workers=args.encryption_workers,
                limit=args.encryption_limit,
                force=args.force_encryption,
            )
            total_errors += enc_stats.errors
        if not args.skip_images:
            sync_product_images(db, workers=args.image_workers)
        export_stats = export_site(db, args.out, force=args.force_export)
        changed = export_stats.written_files + export_stats.removed_files
        finished_at = utc_now_iso()
        db.record_sync_run(
            started_at=started_at,
            finished_at=finished_at,
            products_checked=sync_stats.products_checked,
            new_releases=sync_stats.new_releases,
            manifests_fetched=sync_stats.manifests_fetched,
            lang_fetches=sync_stats.lang_fetches,
            errors=total_errors,
            changed_exports=changed,
        )

    if args.skip_build:
        print("[build] skipped (--skip-build)")
        return 0

    needs_build = args.force_build or changed > 0 or not DIST_INDEX.is_file()
    if needs_build:
        write_meta_timestamp(args.out, finished_at)
        _run_vite_build()
    else:
        write_meta_timestamp(args.out, finished_at, also_sync_dist_dir=WEB_DIR / "dist" / "data")
        print("[build] skipped (no changes exported)")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    with FirmwareDB(args.db) as db:
        summary = db.get_status_summary()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m collector",
        description="Incremental DJI firmware collector and static exporter",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Fetch new releases/notes/manifests and history into SQLite")
    p_sync.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p_sync.add_argument("--products", type=str, default=None, help="Comma-separated product IDs")
    p_sync.add_argument("--workers", type=int, default=8)
    p_sync.add_argument("--force-manifests", action="store_true")
    p_sync.add_argument("--force-notes", action="store_true")
    p_sync.add_argument("--skip-history", action="store_true")
    p_sync.add_argument("--history-workers", type=int, default=16)
    p_sync.add_argument("--history-limit", type=int, default=0)
    p_sync.add_argument("--force-history", action="store_true")
    p_sync.add_argument("--skip-encryption", action="store_true")
    p_sync.add_argument("--encryption-scope", choices=["all", "releases"], default="all")
    p_sync.add_argument("--encryption-workers", type=int, default=8)
    p_sync.add_argument("--encryption-limit", type=int, default=0)
    p_sync.add_argument("--force-encryption", action="store_true")
    p_sync.set_defaults(func=cmd_sync)

    p_hist = sub.add_parser("scan-history", help="Incrementally scan historical module builds")
    p_hist.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p_hist.add_argument("--products", type=str, default=None, help="Comma-separated product IDs")
    p_hist.add_argument("--workers", type=int, default=16)
    p_hist.add_argument("--limit", type=int, default=0)
    p_hist.add_argument("--force", action="store_true")
    p_hist.set_defaults(func=cmd_scan_history)

    p_enc = sub.add_parser("scan-encryption", help="Incrementally probe firmware module encryption headers")
    p_enc.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p_enc.add_argument("--scope", choices=["all", "releases"], default="all")
    p_enc.add_argument("--products", type=str, default=None, help="Comma-separated product IDs")
    p_enc.add_argument("--workers", type=int, default=8)
    p_enc.add_argument("--limit", type=int, default=0)
    p_enc.add_argument("--force", action="store_true")
    p_enc.set_defaults(func=cmd_scan_encryption)

    p_img = sub.add_parser("sync-images", help="Fetch and cache official DJI product thumbnails")
    p_img.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p_img.add_argument("--workers", type=int, default=12)
    p_img.add_argument("--force", action="store_true")
    p_img.set_defaults(func=cmd_sync_images)

    p_disc = sub.add_parser("discover", help="Discover new DJI product IDs from official downloads & DLL")
    p_disc.add_argument("--peek-zips", action="store_true")
    p_disc.set_defaults(func=cmd_discover)

    p_exp = sub.add_parser("export", help="Export static JSON files from SQLite")
    p_exp.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p_exp.add_argument("--out", type=Path, default=DEFAULT_EXPORT_DIR)
    p_exp.add_argument("--force", action="store_true")
    p_exp.set_defaults(func=cmd_export)

    p_run = sub.add_parser("run", help="Sync -> scan history -> sync images -> export -> conditional Vite build")
    p_run.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p_run.add_argument("--out", type=Path, default=DEFAULT_EXPORT_DIR)
    p_run.add_argument("--products", type=str, default=None, help="Comma-separated product IDs")
    p_run.add_argument("--workers", type=int, default=8)
    p_run.add_argument("--force-manifests", action="store_true")
    p_run.add_argument("--force-notes", action="store_true")
    p_run.add_argument("--skip-history", action="store_true")
    p_run.add_argument("--history-workers", type=int, default=16)
    p_run.add_argument("--history-limit", type=int, default=0)
    p_run.add_argument("--force-history", action="store_true")
    p_run.add_argument("--skip-encryption", action="store_true")
    p_run.add_argument("--encryption-scope", choices=["all", "releases"], default="all")
    p_run.add_argument("--encryption-workers", type=int, default=8)
    p_run.add_argument("--encryption-limit", type=int, default=0)
    p_run.add_argument("--force-encryption", action="store_true")
    p_run.add_argument("--skip-images", action="store_true")
    p_run.add_argument("--image-workers", type=int, default=12)
    p_run.add_argument("--force-export", action="store_true")
    p_run.add_argument("--force-build", action="store_true")
    p_run.add_argument("--skip-build", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_status = sub.add_parser("status", help="Show local SQLite cache summary")
    p_status.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p_status.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(line_buffering=True)
            except Exception:
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

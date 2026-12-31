"""Local-only SQLite cache for DJI firmware releases and historical modules."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterable

from .dji_client import ParsedManifest, parse_filename_metadata
from .products import DJIProduct

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = REPO_ROOT / "data" / "dji_firmware.db"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS products (
    product_id      TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    series          TEXT NOT NULL,
    aliases_json    TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',
    last_checked_at TEXT
);

CREATE TABLE IF NOT EXISTS releases (
    product_id       TEXT NOT NULL,
    product_version  TEXT NOT NULL,
    released_time    TEXT NOT NULL DEFAULT '',
    flow             TEXT NOT NULL DEFAULT '',
    note_zh_cn       TEXT NOT NULL DEFAULT '',
    note_en          TEXT NOT NULL DEFAULT '',
    note_ja          TEXT NOT NULL DEFAULT '',
    notes_fetched    INTEGER NOT NULL DEFAULT 0,
    cfg_filename     TEXT NOT NULL DEFAULT '',
    from_date        TEXT NOT NULL DEFAULT '',
    expire_date      TEXT NOT NULL DEFAULT '',
    antirollback     TEXT NOT NULL DEFAULT '',
    manifest_fetched INTEGER NOT NULL DEFAULT 0,
    first_seen_at    TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (product_id, product_version)
);

CREATE TABLE IF NOT EXISTS release_modules (
    product_id      TEXT NOT NULL,
    product_version TEXT NOT NULL,
    seq             INTEGER NOT NULL,
    module_id       TEXT NOT NULL,
    name            TEXT NOT NULL,
    version         TEXT NOT NULL,
    size            INTEGER NOT NULL,
    md5             TEXT NOT NULL,
    filename        TEXT NOT NULL,
    module_group    TEXT NOT NULL,
    PRIMARY KEY (product_id, product_version, seq),
    FOREIGN KEY (product_id, product_version)
        REFERENCES releases(product_id, product_version) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS historical_modules (
    product_id     TEXT NOT NULL,
    module_id      TEXT NOT NULL,
    module_version TEXT NOT NULL,
    module_name    TEXT NOT NULL DEFAULT '',
    build_date     TEXT NOT NULL DEFAULT '',
    ar_tag         TEXT NOT NULL DEFAULT '',
    filename       TEXT NOT NULL,
    first_seen_at  TEXT NOT NULL,
    PRIMARY KEY (product_id, module_id, module_version)
);

CREATE TABLE IF NOT EXISTS module_scan_blocks (
    product_id TEXT NOT NULL,
    module_id  TEXT NOT NULL,
    aa         INTEGER NOT NULL,
    bb         INTEGER NOT NULL,
    cc         INTEGER NOT NULL,
    hit_count  INTEGER NOT NULL DEFAULT 0,
    scanned_at TEXT NOT NULL,
    PRIMARY KEY (product_id, module_id, aa, bb, cc)
);

CREATE TABLE IF NOT EXISTS module_scan_state (
    product_id      TEXT NOT NULL,
    module_id       TEXT NOT NULL,
    latest_version  TEXT NOT NULL DEFAULT '',
    scanned         INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT NOT NULL,
    PRIMARY KEY (product_id, module_id)
);

CREATE TABLE IF NOT EXISTS module_encryption (
    product_id     TEXT NOT NULL,
    module_id      TEXT NOT NULL,
    module_version TEXT NOT NULL,
    filename       TEXT NOT NULL,
    encrypted      INTEGER,
    enc_key        TEXT NOT NULL DEFAULT '',
    auth_key       TEXT NOT NULL DEFAULT '',
    fw_format      TEXT NOT NULL DEFAULT '',
    checked_at     TEXT NOT NULL,
    PRIMARY KEY (product_id, module_id, module_version, filename)
);

CREATE TABLE IF NOT EXISTS product_images (
    product_id TEXT PRIMARY KEY,
    source_url TEXT NOT NULL,
    slug       TEXT NOT NULL,
    file_hash  TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS export_state (
    target       TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    products_checked  INTEGER NOT NULL DEFAULT 0,
    new_releases      INTEGER NOT NULL DEFAULT 0,
    manifests_fetched INTEGER NOT NULL DEFAULT 0,
    lang_fetches      INTEGER NOT NULL DEFAULT 0,
    errors            INTEGER NOT NULL DEFAULT 0,
    changed_exports   INTEGER NOT NULL DEFAULT 0
);
"""


class FirmwareDB:
    def __init__(self, path: Path | str = DEFAULT_DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self.conn.executescript(SCHEMA_SQL)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> FirmwareDB:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def seed_products(self, products: Iterable[DJIProduct]) -> None:
        rows = [
            (
                p.product_id,
                p.name,
                p.series,
                json.dumps(list(p.aliases), ensure_ascii=False),
            )
            for p in products
        ]
        self.conn.executemany(
            """
            INSERT INTO products (product_id, name, series, aliases_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
                name = excluded.name,
                series = excluded.series,
                aliases_json = excluded.aliases_json
            """,
            rows,
        )
        self.conn.commit()

    def update_product_status(self, product_id: str, status: str) -> None:
        self.conn.execute(
            """
            UPDATE products
            SET status = ?, last_checked_at = ?
            WHERE product_id = ?
            """,
            (status, utc_now_iso(), product_id),
        )

    def get_existing_releases(self, product_id: str) -> dict[str, dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT product_version, released_time, flow, note_zh_cn, note_en, note_ja,
                   notes_fetched, cfg_filename, manifest_fetched
            FROM releases
            WHERE product_id = ?
            """,
            (product_id,),
        )
        return {row["product_version"]: dict(row) for row in cur.fetchall()}

    def upsert_release_meta(
        self,
        *,
        product_id: str,
        product_version: str,
        released_time: str,
        flow: str,
        note_zh_cn: str,
        note_en: str | None = None,
        note_ja: str | None = None,
        notes_fetched: int | None = None,
    ) -> None:
        now = utc_now_iso()
        cur = self.conn.execute(
            """
            SELECT released_time, flow, note_zh_cn, note_en, note_ja, notes_fetched
            FROM releases
            WHERE product_id = ? AND product_version = ?
            """,
            (product_id, product_version),
        )
        existing = cur.fetchone()
        if existing is None:
            self.conn.execute(
                """
                INSERT INTO releases (
                    product_id, product_version, released_time, flow,
                    note_zh_cn, note_en, note_ja, notes_fetched,
                    first_seen_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    product_id,
                    product_version,
                    released_time,
                    flow,
                    note_zh_cn,
                    note_en or "",
                    note_ja or "",
                    int(notes_fetched or 0),
                    now,
                    now,
                ),
            )
            return

        new_rt = released_time or existing["released_time"]
        new_flow = flow or existing["flow"]
        new_zh = note_zh_cn if note_zh_cn != "" else existing["note_zh_cn"]
        new_en = existing["note_en"] if note_en is None else note_en
        new_ja = existing["note_ja"] if note_ja is None else note_ja
        new_nf = existing["notes_fetched"] if notes_fetched is None else int(notes_fetched)

        if (
            new_rt != existing["released_time"]
            or new_flow != existing["flow"]
            or new_zh != existing["note_zh_cn"]
            or new_en != existing["note_en"]
            or new_ja != existing["note_ja"]
            or new_nf != existing["notes_fetched"]
        ):
            self.conn.execute(
                """
                UPDATE releases
                SET released_time = ?, flow = ?,
                    note_zh_cn = ?, note_en = ?, note_ja = ?,
                    notes_fetched = ?, updated_at = ?
                WHERE product_id = ? AND product_version = ?
                """,
                (
                    new_rt,
                    new_flow,
                    new_zh,
                    new_en,
                    new_ja,
                    new_nf,
                    now,
                    product_id,
                    product_version,
                ),
            )

    def save_manifest(
        self,
        product_id: str,
        product_version: str,
        manifest: ParsedManifest,
    ) -> None:
        now = utc_now_iso()
        self.conn.execute(
            """
            UPDATE releases
            SET cfg_filename = ?, from_date = ?, expire_date = ?,
                antirollback = ?, manifest_fetched = 1, updated_at = ?
            WHERE product_id = ? AND product_version = ?
            """,
            (
                manifest.cfg_filename,
                manifest.from_date,
                manifest.expire_date,
                manifest.antirollback,
                now,
                product_id,
                product_version,
            ),
        )
        self.conn.execute(
            """
            DELETE FROM release_modules
            WHERE product_id = ? AND product_version = ?
            """,
            (product_id, product_version),
        )
        if manifest.modules:
            self.conn.executemany(
                """
                INSERT INTO release_modules (
                    product_id, product_version, seq, module_id,
                    name, version, size, md5, filename, module_group
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        product_id,
                        product_version,
                        seq,
                        mod.module_id,
                        mod.name,
                        mod.version,
                        mod.size,
                        mod.md5,
                        mod.filename,
                        mod.group,
                    )
                    for seq, mod in enumerate(manifest.modules)
                ],
            )

    # --- Historical module discovery helpers ---

    def seed_historical_from_releases(
        self, product_ids: list[str] | None = None
    ) -> int:
        if product_ids:
            placeholders = ",".join("?" for _ in product_ids)
            cur = self.conn.execute(
                f"""
                SELECT product_id, module_id, version, name, filename
                FROM release_modules
                WHERE product_id IN ({placeholders})
                  AND module_id != '' AND version != '' AND filename != ''
                """,
                tuple(product_ids),
            )
        else:
            cur = self.conn.execute(
                """
                SELECT product_id, module_id, version, name, filename
                FROM release_modules
                WHERE module_id != '' AND version != '' AND filename != ''
                """
            )
        rows: list[tuple[str, str, str, str, str, str, str]] = []
        for r in cur.fetchall():
            bdate, ar_tag = parse_filename_metadata(r["filename"])
            rows.append(
                (
                    r["product_id"],
                    r["module_id"],
                    r["version"],
                    r["name"],
                    bdate,
                    ar_tag,
                    r["filename"],
                )
            )
        inserted = self.upsert_historical_modules(rows)
        self.conn.commit()
        return inserted

    def get_distinct_product_modules(
        self, product_ids: list[str] | None = None
    ) -> list[tuple[str, str, str]]:
        if product_ids:
            placeholders = ",".join("?" for _ in product_ids)
            cur = self.conn.execute(
                f"""
                SELECT product_id, module_id, MAX(name) AS module_name
                FROM release_modules
                WHERE product_id IN ({placeholders}) AND module_id != ''
                GROUP BY product_id, module_id
                ORDER BY product_id, module_id
                """,
                tuple(product_ids),
            )
        else:
            cur = self.conn.execute(
                """
                SELECT product_id, module_id, MAX(name) AS module_name
                FROM release_modules
                WHERE module_id != ''
                GROUP BY product_id, module_id
                ORDER BY product_id, module_id
                """
            )
        return [
            (r["product_id"], r["module_id"], r["module_name"] or "")
            for r in cur.fetchall()
        ]

    def get_seed_versions(self, product_id: str, module_id: str) -> list[str]:
        cur = self.conn.execute(
            """
            SELECT DISTINCT version FROM release_modules
            WHERE product_id = ? AND module_id = ? AND version != ''
            UNION
            SELECT DISTINCT module_version AS version FROM historical_modules
            WHERE product_id = ? AND module_id = ? AND module_version != ''
            """,
            (product_id, module_id, product_id, module_id),
        )
        return [str(r["version"]) for r in cur.fetchall()]

    def get_module_scan_state(
        self, product_id: str, module_id: str
    ) -> dict[str, Any] | None:
        cur = self.conn.execute(
            """
            SELECT product_id, module_id, latest_version, scanned, last_checked_at
            FROM module_scan_state
            WHERE product_id = ? AND module_id = ?
            """,
            (product_id, module_id),
        )
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def set_module_scan_state(
        self,
        product_id: str,
        module_id: str,
        latest_version: str,
        scanned: int,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO module_scan_state (
                product_id, module_id, latest_version, scanned, last_checked_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(product_id, module_id) DO UPDATE SET
                latest_version = CASE
                    WHEN excluded.latest_version != '' THEN excluded.latest_version
                    ELSE module_scan_state.latest_version
                END,
                scanned = MAX(module_scan_state.scanned, excluded.scanned),
                last_checked_at = excluded.last_checked_at
            """,
            (product_id, module_id, latest_version, int(scanned), utc_now_iso()),
        )

    def get_scanned_blocks(
        self, product_id: str, module_id: str
    ) -> set[tuple[int, int, int]]:
        cur = self.conn.execute(
            """
            SELECT aa, bb, cc FROM module_scan_blocks
            WHERE product_id = ? AND module_id = ?
            """,
            (product_id, module_id),
        )
        return {(int(r["aa"]), int(r["bb"]), int(r["cc"])) for r in cur.fetchall()}

    def record_scanned_blocks(
        self,
        product_id: str,
        module_id: str,
        blocks: list[tuple[int, int, int, int]],
    ) -> None:
        if not blocks:
            return
        now = utc_now_iso()
        self.conn.executemany(
            """
            INSERT INTO module_scan_blocks (
                product_id, module_id, aa, bb, cc, hit_count, scanned_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id, module_id, aa, bb, cc) DO UPDATE SET
                hit_count = excluded.hit_count,
                scanned_at = excluded.scanned_at
            """,
            [
                (product_id, module_id, aa, bb, cc, hit_count, now)
                for aa, bb, cc, hit_count in blocks
            ],
        )

    def upsert_historical_modules(
        self, rows: list[tuple[str, str, str, str, str, str, str]]
    ) -> int:
        """Upsert (product_id, module_id, module_version, module_name, build_date, ar_tag, filename)."""
        if not rows:
            return 0
        now = utc_now_iso()
        before = self.conn.total_changes
        self.conn.executemany(
            """
            INSERT INTO historical_modules (
                product_id, module_id, module_version, module_name,
                build_date, ar_tag, filename, first_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id, module_id, module_version) DO UPDATE SET
                module_name = CASE
                    WHEN excluded.module_name != '' THEN excluded.module_name
                    ELSE historical_modules.module_name
                END,
                build_date = CASE
                    WHEN excluded.build_date != '' THEN excluded.build_date
                    ELSE historical_modules.build_date
                END,
                ar_tag = CASE
                    WHEN excluded.ar_tag != '' THEN excluded.ar_tag
                    ELSE historical_modules.ar_tag
                END,
                filename = CASE
                    WHEN excluded.filename != '' THEN excluded.filename
                    ELSE historical_modules.filename
                END
            """,
            [
                (pid, mid, mver, mname, bdate, ar_tag, fname, now)
                for pid, mid, mver, mname, bdate, ar_tag, fname in rows
            ],
        )
        return max(0, self.conn.total_changes - before)

    def count_existing_historical_keys(
        self, product_id: str, module_id: str
    ) -> set[str]:
        cur = self.conn.execute(
            """
            SELECT module_version FROM historical_modules
            WHERE product_id = ? AND module_id = ?
            """,
            (product_id, module_id),
        )
        return {str(r["module_version"]) for r in cur.fetchall()}

    # --- Firmware module encryption helpers ---

    def get_unprobed_modules(
        self,
        *,
        scope: str = "all",
        product_ids: list[str] | None = None,
        force: bool = False,
    ) -> list[dict[str, str]]:
        """Return distinct module files needing encryption probing, formal releases first."""
        norm_ids = [pid.strip() for pid in product_ids if pid.strip()] if product_ids else None
        merged: dict[tuple[str, str, str, str], tuple[int, str]] = {}

        if norm_ids:
            placeholders = ",".join("?" for _ in norm_ids)
            rel_sql = f"""
                SELECT product_id, module_id, version, filename, MAX(product_version) AS product_version
                FROM release_modules
                WHERE product_id IN ({placeholders})
                  AND module_id != '' AND version != '' AND filename != ''
                GROUP BY product_id, module_id, version, filename
            """
            rel_params: tuple[Any, ...] = tuple(norm_ids)
        else:
            rel_sql = """
                SELECT product_id, module_id, version, filename, MAX(product_version) AS product_version
                FROM release_modules
                WHERE module_id != '' AND version != '' AND filename != ''
                GROUP BY product_id, module_id, version, filename
            """
            rel_params = ()

        for r in self.conn.execute(rel_sql, rel_params).fetchall():
            key = (
                str(r["product_id"]),
                str(r["module_id"]),
                str(r["version"]),
                str(r["filename"]),
            )
            merged[key] = (0, str(r["product_version"] or "01.00.0000"))

        if scope == "all":
            if norm_ids:
                placeholders = ",".join("?" for _ in norm_ids)
                hist_sql = f"""
                    SELECT product_id, module_id, module_version, filename
                    FROM historical_modules
                    WHERE product_id IN ({placeholders})
                      AND module_id != '' AND module_version != '' AND filename != ''
                """
                hist_params: tuple[Any, ...] = tuple(norm_ids)
            else:
                hist_sql = """
                    SELECT product_id, module_id, module_version, filename
                    FROM historical_modules
                    WHERE module_id != '' AND module_version != '' AND filename != ''
                """
                hist_params = ()

            for r in self.conn.execute(hist_sql, hist_params).fetchall():
                key = (
                    str(r["product_id"]),
                    str(r["module_id"]),
                    str(r["module_version"]),
                    str(r["filename"]),
                )
                if key not in merged:
                    merged[key] = (1, "01.00.0000")

        already_probed: set[tuple[str, str, str, str]] = set()
        if not force:
            if norm_ids:
                placeholders = ",".join("?" for _ in norm_ids)
                p_sql = f"""
                    SELECT product_id, module_id, module_version, filename
                    FROM module_encryption
                    WHERE product_id IN ({placeholders})
                """
                p_params: tuple[Any, ...] = tuple(norm_ids)
            else:
                p_sql = "SELECT product_id, module_id, module_version, filename FROM module_encryption"
                p_params = ()
            already_probed = {
                (
                    str(r["product_id"]),
                    str(r["module_id"]),
                    str(r["module_version"]),
                    str(r["filename"]),
                )
                for r in self.conn.execute(p_sql, p_params).fetchall()
            }

        candidates: list[tuple[int, str, str, str, str, str]] = []
        for (pid, mid, mver, fname), (prio, pver) in merged.items():
            if (pid, mid, mver, fname) in already_probed:
                continue
            candidates.append((prio, pid, mid, mver, fname, pver))

        candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]), reverse=False)
        # Keep priority ASC, product_id ASC, module_id ASC, module_version DESC
        candidates.sort(key=lambda item: item[3], reverse=True)
        candidates.sort(key=lambda item: (item[0], item[1], item[2]))

        return [
            {
                "product_id": pid,
                "product_version": pver,
                "module_id": mid,
                "module_version": mver,
                "filename": fname,
            }
            for _prio, pid, mid, mver, fname, pver in candidates
        ]

    def upsert_module_encryption(
        self,
        rows: list[tuple[str, str, str, str, int | None, str, str, str]],
    ) -> None:
        """Upsert (product_id, module_id, module_version, filename, encrypted, enc_key, auth_key, fw_format)."""
        if not rows:
            return
        now = utc_now_iso()
        self.conn.executemany(
            """
            INSERT INTO module_encryption (
                product_id, module_id, module_version, filename,
                encrypted, enc_key, auth_key, fw_format, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id, module_id, module_version, filename) DO UPDATE SET
                encrypted = excluded.encrypted,
                enc_key = excluded.enc_key,
                auth_key = excluded.auth_key,
                fw_format = excluded.fw_format,
                checked_at = excluded.checked_at
            """,
            [
                (pid, mid, mver, fname, enc, enc_key, auth_key, fw_format, now)
                for pid, mid, mver, fname, enc, enc_key, auth_key, fw_format in rows
            ],
        )

    def commit(self) -> None:
        self.conn.commit()

    def get_product_image(self, product_id: str) -> dict[str, Any] | None:
        cur = self.conn.execute(
            "SELECT product_id, source_url, slug, file_hash, updated_at FROM product_images WHERE product_id = ?",
            (product_id,),
        )
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def upsert_product_image(
        self, product_id: str, source_url: str, slug: str, file_hash: str
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO product_images (product_id, source_url, slug, file_hash, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
                source_url = excluded.source_url,
                slug = excluded.slug,
                file_hash = excluded.file_hash,
                updated_at = excluded.updated_at
            """,
            (product_id, source_url, slug, file_hash, utc_now_iso()),
        )

    def get_export_hash(self, target: str) -> str | None:
        cur = self.conn.execute(
            "SELECT content_hash FROM export_state WHERE target = ?",
            (target,),
        )
        row = cur.fetchone()
        return row["content_hash"] if row is not None else None

    def set_export_hash(self, target: str, content_hash: str) -> None:
        self.conn.execute(
            """
            INSERT INTO export_state (target, content_hash, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(target) DO UPDATE SET
                content_hash = excluded.content_hash,
                updated_at = excluded.updated_at
            """,
            (target, content_hash, utc_now_iso()),
        )

    def delete_export_hash(self, target: str) -> None:
        self.conn.execute("DELETE FROM export_state WHERE target = ?", (target,))

    def get_products_with_releases(self) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT p.product_id, p.name, p.series, p.aliases_json,
                   COUNT(r.product_version) AS release_count
            FROM products p
            INNER JOIN releases r ON r.product_id = p.product_id
            GROUP BY p.product_id
            """
        )
        return [dict(row) for row in cur.fetchall()]

    def get_products_for_export(self) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT p.product_id, p.name, p.series, p.aliases_json,
                   (SELECT COUNT(*) FROM releases r WHERE r.product_id = p.product_id) AS release_count,
                   (SELECT COUNT(*) FROM historical_modules h WHERE h.product_id = p.product_id) AS historical_count
            FROM products p
            WHERE EXISTS (SELECT 1 FROM releases r WHERE r.product_id = p.product_id)
               OR EXISTS (SELECT 1 FROM historical_modules h WHERE h.product_id = p.product_id)
            """
        )
        return [dict(row) for row in cur.fetchall()]

    def get_releases_for_product(self, product_id: str) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT product_id, product_version, released_time, flow,
                   note_zh_cn, note_en, note_ja, cfg_filename,
                   from_date, expire_date, antirollback, manifest_fetched
            FROM releases
            WHERE product_id = ?
            """,
            (product_id,),
        )
        return [dict(row) for row in cur.fetchall()]

    def get_modules_for_product(self, product_id: str) -> dict[str, list[dict[str, Any]]]:
        cur = self.conn.execute(
            """
            SELECT rm.product_version, rm.seq, rm.module_id, rm.name, rm.version,
                   rm.size, rm.md5, rm.filename, rm.module_group,
                   e.encrypted,
                   COALESCE(e.enc_key, '') AS enc_key,
                   COALESCE(e.fw_format, '') AS fw_format
            FROM release_modules rm
            LEFT JOIN module_encryption e
              ON e.product_id = rm.product_id
             AND e.module_id = rm.module_id
             AND e.module_version = rm.version
             AND e.filename = rm.filename
            WHERE rm.product_id = ?
            ORDER BY rm.product_version, rm.seq
            """,
            (product_id,),
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in cur.fetchall():
            grouped.setdefault(row["product_version"], []).append(dict(row))
        return grouped

    def get_historical_modules_for_product(self, product_id: str) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT h.product_id, h.module_id, h.module_name, h.module_version,
                   h.build_date, h.ar_tag, h.filename,
                   e.encrypted,
                   COALESCE(e.enc_key, '') AS enc_key,
                   COALESCE(e.fw_format, '') AS fw_format
            FROM historical_modules h
            LEFT JOIN module_encryption e
              ON e.product_id = h.product_id
             AND e.module_id = h.module_id
             AND e.module_version = h.module_version
             AND e.filename = h.filename
            WHERE h.product_id = ?
            """,
            (product_id,),
        )
        return [dict(row) for row in cur.fetchall()]

    def get_historical_counts_by_product(self) -> dict[str, int]:
        cur = self.conn.execute(
            """
            SELECT product_id, COUNT(*) AS cnt
            FROM historical_modules
            GROUP BY product_id
            """
        )
        return {str(r["product_id"]): int(r["cnt"]) for r in cur.fetchall()}

    def get_all_releases_index(self) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT r.product_id, p.name AS product_name, p.series,
                   r.product_version, r.released_time, r.antirollback,
                   COUNT(m.seq) AS module_count,
                   COALESCE(SUM(m.size), 0) AS total_size
            FROM releases r
            INNER JOIN products p ON p.product_id = r.product_id
            LEFT JOIN release_modules m
              ON m.product_id = r.product_id AND m.product_version = r.product_version
            GROUP BY r.product_id, r.product_version
            """
        )
        return [dict(row) for row in cur.fetchall()]

    def get_all_historical_modules(self) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT h.product_id, p.name AS product_name, p.series,
                   h.module_id, h.module_name, h.module_version,
                   h.build_date, h.ar_tag, h.filename,
                   e.encrypted,
                   COALESCE(e.enc_key, '') AS enc_key,
                   COALESCE(e.fw_format, '') AS fw_format
            FROM historical_modules h
            INNER JOIN products p ON p.product_id = h.product_id
            LEFT JOIN module_encryption e
              ON e.product_id = h.product_id
             AND e.module_id = h.module_id
             AND e.module_version = h.module_version
             AND e.filename = h.filename
            """
        )
        return [dict(row) for row in cur.fetchall()]

    def record_sync_run(
        self,
        *,
        started_at: str,
        finished_at: str,
        products_checked: int,
        new_releases: int,
        manifests_fetched: int,
        lang_fetches: int,
        errors: int,
        changed_exports: int,
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO sync_runs (
                started_at, finished_at, products_checked, new_releases,
                manifests_fetched, lang_fetches, errors, changed_exports
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                started_at,
                finished_at,
                products_checked,
                new_releases,
                manifests_fetched,
                lang_fetches,
                errors,
                changed_exports,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def get_status_summary(self) -> dict[str, Any]:
        products_total = self.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        products_ok = self.conn.execute(
            "SELECT COUNT(*) FROM products WHERE status = 'ok'"
        ).fetchone()[0]
        products_with_releases = self.conn.execute(
            "SELECT COUNT(DISTINCT product_id) FROM releases"
        ).fetchone()[0]
        releases_total = self.conn.execute("SELECT COUNT(*) FROM releases").fetchone()[0]
        manifests_total = self.conn.execute(
            "SELECT COUNT(*) FROM releases WHERE manifest_fetched = 1"
        ).fetchone()[0]
        modules_total = self.conn.execute(
            "SELECT COUNT(*) FROM release_modules"
        ).fetchone()[0]
        historical_modules_total = self.conn.execute(
            "SELECT COUNT(*) FROM historical_modules"
        ).fetchone()[0]
        scanned_module_pairs = self.conn.execute(
            "SELECT COUNT(*) FROM module_scan_state WHERE scanned = 1"
        ).fetchone()[0]
        total_module_pairs = self.conn.execute(
            "SELECT COUNT(*) FROM (SELECT DISTINCT product_id, module_id FROM release_modules WHERE module_id != '')"
        ).fetchone()[0]
        encryption_checked = self.conn.execute(
            "SELECT COUNT(*) FROM module_encryption"
        ).fetchone()[0]
        encryption_encrypted = self.conn.execute(
            "SELECT COUNT(*) FROM module_encryption WHERE encrypted = 1"
        ).fetchone()[0]
        encryption_unencrypted = self.conn.execute(
            "SELECT COUNT(*) FROM module_encryption WHERE encrypted = 0"
        ).fetchone()[0]
        encryption_unknown = self.conn.execute(
            "SELECT COUNT(*) FROM module_encryption WHERE encrypted IS NULL"
        ).fetchone()[0]
        last_run_row = self.conn.execute(
            "SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return {
            "db_path": str(self.path),
            "products_total": products_total,
            "products_ok": products_ok,
            "products_with_releases": products_with_releases,
            "releases_total": releases_total,
            "manifests_total": manifests_total,
            "modules_total": modules_total,
            "historical_modules_total": historical_modules_total,
            "scanned_module_pairs": scanned_module_pairs,
            "total_module_pairs": total_module_pairs,
            "encryption_checked": encryption_checked,
            "encryption_encrypted": encryption_encrypted,
            "encryption_unencrypted": encryption_unencrypted,
            "encryption_unknown": encryption_unknown,
            "last_run": dict(last_run_row) if last_run_row is not None else None,
        }

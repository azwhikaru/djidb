"""Incremental firmware module header prober and encryption classifier."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import http.client
import json
import struct
import sys
import threading
import time
from typing import Protocol
import urllib.parse

from . import dji_client
from .db import FirmwareDB
from .products import DJI_PRODUCT_BY_ID

_PROBE_BYTES = 192
_MAX_READ_BYTES = 256
_USER_AGENT = "DJI-Firmware-Tool"

_PLAIN_MAGICS: tuple[bytes, ...] = (
    b"PK\x03\x04",
    b"\x7fELF",
    b"\x1f\x8b",
    b"hsqs",
    b"ANDROID!",
    b"\x27\x05\x19\x56",
    b"\xd0\x0d\xfe\xed",
)


class RecordNotFoundError(dji_client.DJIClientError):
    """Raised when a firmware module record or CDN file permanently does not exist."""


@dataclass(frozen=True)
class EncryptionInfo:
    encrypted: bool | None
    enc_key: str
    auth_key: str
    fw_format: str


@dataclass(frozen=True)
class EncryptionScanStats:
    total_candidates: int
    probed: int
    encrypted: int
    unencrypted: int
    unknown: int
    errors: int
    waf_aborted: bool
    elapsed_sec: float


class HeaderProber(Protocol):
    def fetch_header(
        self,
        product_id: str,
        product_version: str,
        module_id: str,
        module_version: str,
        filename: str,
        secret: bytes,
    ) -> bytes: ...


def _clean_ascii_tag(raw: bytes) -> str:
    if not raw or raw == b"\x00\x00\x00\x00":
        return ""
    if all(32 <= b <= 126 for b in raw):
        return raw.decode("ascii").strip()
    return ""


def _is_power_of_two(val: int) -> bool:
    return val > 0 and (val & (val - 1)) == 0


def _looks_like_arm_vector_table(raw: bytes) -> bool:
    if len(raw) < 16:
        return False
    sp, reset, nmi, hf = struct.unpack_from("<4I", raw, 0)
    sp_ok = 0x1FFF0000 <= sp <= 0x20200000 and (sp % 4) == 0
    reset_ok = (reset & 1) == 1 and (
        reset < 0x00800000
        or 0x08000000 <= reset < 0x08800000
        or 0x10000000 <= reset < 0x10800000
    )
    nmi_ok = nmi == 0 or (nmi & 1) == 1
    hf_ok = hf == 0 or (hf & 1) == 1
    return sp_ok and reset_ok and nmi_ok and hf_ok


def classify_firmware_header(data: bytes) -> EncryptionInfo:
    """Classify firmware container format and encryption status from leading bytes."""
    if not data:
        return EncryptionInfo(None, "", "", "other_empty")

    if len(data) >= 64 and data[:4] == b"IM*H":
        hdr_ver = struct.unpack_from("<I", data, 4)[0]
        _auth_alg, enc_alg = struct.unpack_from("<HH", data, 0x24)
        auth_key = _clean_ascii_tag(data[0x28:0x2C])
        enc_key_raw = data[0x2C:0x30]
        enc_key = _clean_ascii_tag(enc_key_raw)
        iv_nz = any(data[0x30:0x40])
        is_enc = (
            bool(enc_key)
            or enc_key_raw != b"\x00\x00\x00\x00"
            or (hdr_ver >= 2 and enc_alg != 0)
            or iv_nz
        )
        return EncryptionInfo(
            encrypted=is_enc,
            enc_key=enc_key if is_enc else "",
            auth_key=auth_key,
            fw_format=f"imh_v{hdr_ver}",
        )

    if len(data) >= 16 and data[:4] == b"\xc3\xc3\xc3\xc3":
        hdr_sz = struct.unpack_from("<I", data, 4)[0]
        uncomp_sz = struct.unpack_from("<I", data, 12)[0]
        if 0x20 <= hdr_sz <= len(data) - 13:
            payload = data[hdr_sz:]
            if payload[0] == 0x5D and len(payload) >= 13:
                dict_sz = struct.unpack_from("<I", payload, 1)[0]
                lzma_sz = struct.unpack_from("<Q", payload, 5)[0]
                if (
                    _is_power_of_two(dict_sz)
                    and 4096 <= dict_sz <= (1 << 28)
                    and lzma_sz == uncomp_sz
                ):
                    return EncryptionInfo(False, "", "", "c3_lzma")
            if _looks_like_arm_vector_table(payload[:16]):
                return EncryptionInfo(False, "", "", "c3_raw")
        return EncryptionInfo(None, "", "", "c3_unknown")

    if len(data) >= 32 and data[:4] == b"\xa5\x5a\x55\xaa":
        return EncryptionInfo(False, "", "", "a55a")

    for magic in _PLAIN_MAGICS:
        if data.startswith(magic):
            return EncryptionInfo(False, "", "", "plain")

    if _looks_like_arm_vector_table(data[:16]):
        return EncryptionInfo(False, "", "", "arm_raw")

    prefix_hex = data[:4].hex() if len(data) >= 4 else data.hex()
    return EncryptionInfo(None, "", "", f"other_{prefix_hex}")


class _KeepAliveHeaderProber:
    """Thread-local keep-alive HTTPS prober for DJI 302 redirects and CDN byte ranges."""

    def __init__(self, timeout: float = 12.0) -> None:
        self._timeout = timeout
        self._ctx = dji_client._get_ssl_context()
        self._local = threading.local()
        self._lock = threading.Lock()
        self._all_conns: list[http.client.HTTPSConnection] = []

    def _register(self, conn: http.client.HTTPSConnection) -> None:
        with self._lock:
            self._all_conns.append(conn)

    def _close_conn(self, conn: http.client.HTTPSConnection | None) -> None:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    def _get_dji_conn(self) -> http.client.HTTPSConnection:
        conn: http.client.HTTPSConnection | None = getattr(self._local, "dji_conn", None)
        if conn is None:
            conn = http.client.HTTPSConnection(
                dji_client.ALLOWED_HOSTNAME, 443, timeout=self._timeout, context=self._ctx
            )
            self._local.dji_conn = conn
            self._register(conn)
        return conn

    def _reset_dji_conn(self) -> None:
        conn: http.client.HTTPSConnection | None = getattr(self._local, "dji_conn", None)
        self._close_conn(conn)
        self._local.dji_conn = None

    def _get_cdn_conn(self, host: str) -> http.client.HTTPSConnection:
        cdn_map: dict[str, http.client.HTTPSConnection] = getattr(self._local, "cdn_conns", {})
        if not hasattr(self._local, "cdn_conns"):
            self._local.cdn_conns = cdn_map
        conn = cdn_map.get(host)
        if conn is None:
            conn = http.client.HTTPSConnection(
                host, 443, timeout=self._timeout, context=self._ctx
            )
            cdn_map[host] = conn
            self._register(conn)
        return conn

    def _reset_cdn_conn(self, host: str) -> None:
        cdn_map: dict[str, http.client.HTTPSConnection] = getattr(self._local, "cdn_conns", {})
        self._close_conn(cdn_map.pop(host, None))

    def _resolve_cdn_url(self, signed_url: str) -> str:
        parsed = urllib.parse.urlparse(signed_url)
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        headers = {"User-Agent": _USER_AGENT, "Accept": "*/*", "Connection": "keep-alive"}
        last_exc: Exception | None = None
        for attempt in range(4):
            try:
                conn = self._get_dji_conn()
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()
                location = resp.getheader("Location") or ""
                if resp.status in (301, 302, 303, 307, 308):
                    resp.read()
                    if not dji_client.is_allowed_cdn_url(location):
                        raise dji_client.DJIClientError(f"disallowed redirect target: {location}")
                    return location
                body = resp.read(2048)
                if resp.status == 200 and dji_client._is_waf_html(body):
                    self._reset_dji_conn()
                    raise dji_client.WAFBlockedError("WAF challenge returned by /getfile/firmware")
                if resp.status in (403, 405, 429) and dji_client._is_waf_html(body):
                    self._reset_dji_conn()
                    raise dji_client.WAFBlockedError(
                        f"WAF challenge (HTTP {resp.status}) returned by /getfile/firmware"
                    )
                if resp.status == 200:
                    try:
                        obj = json.loads(body.decode("utf-8", "replace"))
                    except json.JSONDecodeError:
                        obj = None
                    if dji_client._is_not_found_payload(obj):
                        raise RecordNotFoundError("record not found via /getfile/firmware")
                if resp.status in dji_client._RETRYABLE_STATUSES and attempt < 3:
                    retry_after = (
                        resp.getheader("Retry-After")
                        if hasattr(resp, "getheader")
                        else None
                    )
                    if resp.status >= 500:
                        self._reset_dji_conn()
                    dji_client._retry_sleep(attempt, retry_after)
                    continue
                raise dji_client.DJIClientError(
                    f"unexpected /getfile/firmware status={resp.status}"
                )
            except (dji_client.WAFBlockedError, RecordNotFoundError):
                raise
            except (http.client.HTTPException, OSError, TimeoutError) as exc:
                last_exc = exc
                self._reset_dji_conn()
                if attempt == 3:
                    raise dji_client.DJIClientError(f"redirect error: {exc}") from exc
        raise dji_client.DJIClientError(f"redirect error: {last_exc}")

    def _resolve_downpath_cdn_url(
        self, secret: bytes, product_id: str, module_id: str, module_version: str
    ) -> str:
        path = dji_client.prepare_downpath_path(secret, product_id, module_id, module_version)
        headers = {"User-Agent": _USER_AGENT, "Accept": "*/*", "Connection": "keep-alive"}
        last_exc: Exception | None = None
        for attempt in range(4):
            try:
                conn = self._get_dji_conn()
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()
                body = resp.read()
                if resp.status in (200, 403, 405, 429) and dji_client._is_waf_html(body):
                    self._reset_dji_conn()
                    raise dji_client.WAFBlockedError("WAF challenge returned by /getfile/downpath")
                if resp.status in dji_client._RETRYABLE_STATUSES and attempt < 3:
                    retry_after = (
                        resp.getheader("Retry-After")
                        if hasattr(resp, "getheader")
                        else None
                    )
                    if resp.status >= 500:
                        self._reset_dji_conn()
                    dji_client._retry_sleep(attempt, retry_after)
                    continue
                if resp.status == 200:
                    try:
                        data = json.loads(body.decode("utf-8", "replace"))
                    except json.JSONDecodeError as exc:
                        raise dji_client.DJIClientError(
                            f"invalid /getfile/downpath JSON: {exc}"
                        ) from exc
                    if isinstance(data, dict) and data.get("code") == 0:
                        url = str(data.get("url", "")).strip()
                        if dji_client.is_allowed_cdn_url(url):
                            return url
                        raise dji_client.DJIClientError(
                            f"disallowed downpath URL target: {url}"
                        )
                    raise RecordNotFoundError("record not found via /getfile/downpath")
                raise dji_client.DJIClientError(
                    f"unexpected /getfile/downpath status={resp.status}"
                )
            except (dji_client.WAFBlockedError, RecordNotFoundError):
                raise
            except (http.client.HTTPException, OSError, TimeoutError) as exc:
                last_exc = exc
                self._reset_dji_conn()
                if attempt == 3:
                    raise dji_client.DJIClientError(f"downpath error: {exc}") from exc
        raise dji_client.DJIClientError(f"downpath error: {last_exc}")

    def _fetch_cdn_head(self, cdn_url: str) -> bytes:
        parsed = urllib.parse.urlparse(cdn_url)
        host = parsed.hostname or ""
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        headers = {
            "User-Agent": _USER_AGENT,
            "Range": f"bytes=0-{_PROBE_BYTES - 1}",
            "Connection": "keep-alive",
        }
        last_exc: Exception | None = None
        for attempt in range(4):
            try:
                conn = self._get_cdn_conn(host)
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()
                if resp.status == 206:
                    data = resp.read(_MAX_READ_BYTES)
                    return data[:_PROBE_BYTES]
                if resp.status == 200:
                    data = resp.read(_MAX_READ_BYTES)
                    cl_header = resp.getheader("Content-Length") or ""
                    try:
                        content_len = int(cl_header)
                    except ValueError:
                        content_len = -1
                    if content_len < 0 or content_len > _MAX_READ_BYTES:
                        self._reset_cdn_conn(host)
                    return data[:_PROBE_BYTES]
                if resp.status == 404:
                    resp.read(512)
                    self._reset_cdn_conn(host)
                    raise RecordNotFoundError("CDN HTTP 404")
                if resp.status in dji_client._RETRYABLE_STATUSES and attempt < 3:
                    retry_after = (
                        resp.getheader("Retry-After")
                        if hasattr(resp, "getheader")
                        else None
                    )
                    resp.read(512)
                    self._reset_cdn_conn(host)
                    dji_client._retry_sleep(attempt, retry_after)
                    continue
                resp.read(512)
                self._reset_cdn_conn(host)
                raise dji_client.DJIClientError(f"CDN HTTP {resp.status}")
            except RecordNotFoundError:
                raise
            except (http.client.HTTPException, OSError, TimeoutError) as exc:
                last_exc = exc
                self._reset_cdn_conn(host)
                if attempt == 3:
                    raise dji_client.DJIClientError(f"CDN error: {exc}") from exc
        raise dji_client.DJIClientError(f"CDN error: {last_exc}")

    def fetch_header(
        self,
        product_id: str,
        product_version: str,
        module_id: str,
        module_version: str,
        filename: str,
        secret: bytes,
    ) -> bytes:
        signed_url = dji_client.build_module_download_url(
            secret,
            product_id,
            product_version or "01.00.0000",
            module_id,
            module_version,
            filename,
        )
        try:
            cdn_url = self._resolve_cdn_url(signed_url)
        except RecordNotFoundError:
            cdn_url = self._resolve_downpath_cdn_url(
                secret, product_id, module_id, module_version
            )
        return self._fetch_cdn_head(cdn_url)

    def close(self) -> None:
        with self._lock:
            conns = list(self._all_conns)
            self._all_conns.clear()
        for conn in conns:
            self._close_conn(conn)


def scan_module_encryption(
    db: FirmwareDB,
    *,
    scope: str = "all",
    product_ids: list[str] | None = None,
    workers: int = 8,
    limit: int = 0,
    force: bool = False,
    secret: bytes | None = None,
    prober: HeaderProber | None = None,
) -> EncryptionScanStats:
    """Incrementally probe firmware module headers and cache encryption status in SQLite."""
    t0 = time.monotonic()
    sec = dji_client.get_secret() if secret is None else secret

    normalized_ids: list[str] | None = None
    if product_ids:
        normalized_ids = [
            DJI_PRODUCT_BY_ID[pid.strip().lower()].product_id
            for pid in product_ids
            if pid.strip().lower() in DJI_PRODUCT_BY_ID
        ]

    candidates = db.get_unprobed_modules(
        scope=scope, product_ids=normalized_ids, force=force
    )
    total_candidates = len(candidates)
    if limit > 0:
        candidates = candidates[:limit]

    if not candidates:
        print(f"[encrypt] 0 modules need probing (scope={scope}, all cached)")
        return EncryptionScanStats(
            total_candidates=0,
            probed=0,
            encrypted=0,
            unencrypted=0,
            unknown=0,
            errors=0,
            waf_aborted=False,
            elapsed_sec=time.monotonic() - t0,
        )

    owns_prober = prober is None
    active_prober: HeaderProber = _KeepAliveHeaderProber() if prober is None else prober
    max_workers = max(1, workers)
    waf_event = threading.Event()

    probed = 0
    encrypted_count = 0
    unencrypted_count = 0
    unknown_count = 0
    errors = 0
    pending_rows: list[tuple[str, str, str, str, int | None, str, str, str]] = []

    print(
        f"[encrypt] probing {len(candidates)}/{total_candidates} modules "
        f"(scope={scope}, workers={max_workers})..."
    )

    def _run_one(item: dict[str, str]) -> tuple[dict[str, str], EncryptionInfo] | None:
        if waf_event.is_set():
            return None
        raw = active_prober.fetch_header(
            item["product_id"],
            item["product_version"],
            item["module_id"],
            item["module_version"],
            item["filename"],
            sec,
        )
        return item, classify_firmware_header(raw)

    try:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map = {pool.submit(_run_one, item): item for item in candidates}
            done_count = 0
            for fut in as_completed(future_map):
                item = future_map[fut]
                done_count += 1
                try:
                    result = fut.result()
                    if result is None:
                        continue
                    rec, info = result
                    enc_int = None if info.encrypted is None else (1 if info.encrypted else 0)
                    pending_rows.append(
                        (
                            rec["product_id"],
                            rec["module_id"],
                            rec["module_version"],
                            rec["filename"],
                            enc_int,
                            info.enc_key,
                            info.auth_key,
                            info.fw_format,
                        )
                    )
                    probed += 1
                    if info.encrypted is True:
                        encrypted_count += 1
                    elif info.encrypted is False:
                        unencrypted_count += 1
                    else:
                        unknown_count += 1
                except dji_client.WAFBlockedError as exc:
                    errors += 1
                    if not waf_event.is_set():
                        waf_event.set()
                        print(
                            f"[encrypt] WAF challenge detected ({exc}); aborting cleanly and saving progress",
                            file=sys.stderr,
                        )
                    for pending_fut in future_map:
                        pending_fut.cancel()
                    break
                except RecordNotFoundError:
                    pending_rows.append(
                        (
                            item["product_id"],
                            item["module_id"],
                            item["module_version"],
                            item["filename"],
                            None,
                            "",
                            "",
                            "not_found",
                        )
                    )
                    probed += 1
                    unknown_count += 1
                except Exception as exc:
                    errors += 1
                    if errors <= 10:
                        print(
                            f"[encrypt] error {item['product_id']}/{item['module_id']} "
                            f"{item['module_version']}: {exc}",
                            file=sys.stderr,
                        )

                if len(pending_rows) >= 100:
                    db.upsert_module_encryption(pending_rows)
                    db.commit()
                    pending_rows.clear()
                if done_count % 200 == 0 or done_count == len(candidates):
                    print(
                        f"[encrypt] progress {done_count}/{len(candidates)} | "
                        f"enc={encrypted_count} plain={unencrypted_count} "
                        f"unknown={unknown_count} errors={errors}"
                    )

        if pending_rows:
            db.upsert_module_encryption(pending_rows)
            db.commit()
            pending_rows.clear()
    finally:
        if owns_prober and hasattr(active_prober, "close"):
            active_prober.close()

    elapsed = time.monotonic() - t0
    stats = EncryptionScanStats(
        total_candidates=total_candidates,
        probed=probed,
        encrypted=encrypted_count,
        unencrypted=unencrypted_count,
        unknown=unknown_count,
        errors=errors,
        waf_aborted=waf_event.is_set(),
        elapsed_sec=elapsed,
    )
    print(
        f"[encrypt] done in {elapsed:.1f}s | probed={stats.probed} "
        f"enc={stats.encrypted} plain={stats.unencrypted} unknown={stats.unknown} "
        f"errors={stats.errors} waf_aborted={stats.waf_aborted}"
    )
    return stats

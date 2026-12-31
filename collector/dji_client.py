"""DJI official firmware metadata client, request signing, and downpath pool."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ALLOWED_HOST = "https://mydjiflight.dji.com"
ALLOWED_HOSTNAME = "mydjiflight.dji.com"
SECRET_LENGTH = 32
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DOTENV_PATH = REPO_ROOT / ".env"

_ALLOWED_CDN_SUFFIXES = (".djicdn.com", ".dji.com", ".djiservice.org")
_FILENAME_VER_RE = re.compile(r"_v(\d{2}\.\d{2}\.\d{2}\.\d{2})_")
_FILENAME_DATE_RE = re.compile(r"_(\d{4})(\d{2})(\d{2})(?:[_.]|$)")
_FILENAME_AR_RE = re.compile(r"\.(ar\d+)\.")
_VER_TUPLE_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{2})\.(\d{2})$")

_USER_AGENT = "DJI-Firmware-Tool"
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
_SSL_CTX_LOCK = threading.Lock()
_SHARED_SSL_CTX: ssl.SSLContext | None = None
_SHARED_OPENER: urllib.request.OpenerDirector | None = None
_THREAD_LOCAL = threading.local()


class DJIClientError(RuntimeError):
    """Raised when querying DJI firmware endpoints fails."""


class WAFBlockedError(DJIClientError):
    """Raised when an endpoint returns a WAF / challenge HTML page."""


def _retry_sleep(attempt: int, retry_after: str | None = None) -> None:
    delay = 0.6 * (2**attempt)
    if retry_after:
        try:
            parsed = float(retry_after.strip())
            if parsed > 0:
                delay = min(max(parsed, 0.5), 10.0)
        except ValueError:
            pass
    time.sleep(min(delay, 10.0))


def _is_waf_html(raw: bytes) -> bool:
    head = raw[:512].lower()
    return b"aliyun_waf" in head or b"<textarea id=\"renderdata\"" in head or head.lstrip().startswith((b"<!doctype html", b"<html"))


@dataclass(frozen=True)
class RemoteRelease:
    product_version: str
    released_time: str
    flow: str
    release_note: str


@dataclass(frozen=True)
class ParsedModule:
    module_id: str
    name: str
    version: str
    size: int
    md5: str
    filename: str
    group: str


@dataclass(frozen=True)
class ParsedManifest:
    device_id: str
    product_version: str
    from_date: str
    expire_date: str
    antirollback: str
    cfg_filename: str
    modules: tuple[ParsedModule, ...]


def _read_dotenv_var(name: str, dotenv_path: Path) -> str:
    """Read a variable from a local .env file if present."""
    if not dotenv_path.is_file():
        return ""
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        if key.strip() != name:
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1].strip()
        return val
    return ""


def get_secret(dotenv_path: Path | None = None) -> bytes:
    """Return signing secret from local .env first, falling back to DJI_APP_SECRET env var."""
    env_file = DEFAULT_DOTENV_PATH if dotenv_path is None else dotenv_path
    raw_val = _read_dotenv_var("DJI_APP_SECRET", env_file)
    if not raw_val:
        raw_val = os.environ.get("DJI_APP_SECRET", "").strip()
    if not raw_val:
        raise ValueError(
            "DJI_APP_SECRET is required (set it in local .env or the DJI_APP_SECRET environment variable)"
        )
    raw = raw_val.encode("ascii", errors="strict")
    if len(raw) != SECRET_LENGTH:
        raise ValueError(f"DJI_APP_SECRET must be {SECRET_LENGTH} ASCII bytes")
    return raw


def sign_md5(secret: bytes | bytearray, *values: str) -> str:
    """Compute DJI /getfile MD5 signature without exposing the secret."""
    if not isinstance(secret, (bytes, bytearray)) or len(secret) != SECRET_LENGTH:
        raise ValueError("invalid signing secret shape")
    digest = hashlib.md5(usedforsecurity=False)
    digest.update(secret)
    for val in values:
        digest.update(val.encode("utf-8"))
    return digest.hexdigest()


def parse_version_tuple(version: str) -> tuple[int, int, int, int] | None:
    match = _VER_TUPLE_RE.match(version.strip())
    if not match:
        return None
    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        int(match.group(4)),
    )


def parse_filename_metadata(filename: str) -> tuple[str, str]:
    date_match = _FILENAME_DATE_RE.search(filename)
    build_date = (
        f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}"
        if date_match
        else ""
    )
    ar_match = _FILENAME_AR_RE.search(filename)
    ar_tag = ar_match.group(1) if ar_match else ""
    return build_date, ar_tag


def extract_version_from_filename(filename: str) -> str:
    match = _FILENAME_VER_RE.search(filename)
    return match.group(1) if match else ""


def is_allowed_cdn_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(host == suffix[1:] or host.endswith(suffix) for suffix in _ALLOWED_CDN_SUFFIXES)


def build_manifest_download_url(
    secret: bytes | bytearray,
    product_id: str,
    product_version: str,
) -> str:
    """Build a permanent signed /getfile/download URL for a release .cfg.sig manifest."""
    pid = product_id.strip()
    pver = product_version.strip()
    sig = sign_md5(secret, pid, pver, "")
    qs = urllib.parse.urlencode(
        {
            "product_id": pid,
            "product_version": pver,
            "token": "",
            "signature": sig,
        }
    )
    return f"{ALLOWED_HOST}/getfile/download?{qs}"


def build_module_download_url(
    secret: bytes | bytearray,
    product_id: str,
    product_version: str,
    module_id: str,
    module_version: str,
    filename: str,
) -> str:
    """Build a permanent signed /getfile/firmware URL for a module file."""
    pid = product_id.strip()
    pver = product_version.strip()
    mid = module_id.strip()
    mver = module_version.strip()
    fname = filename.strip()
    sig = sign_md5(secret, pid, pver, mid, mver, "")
    qs = urllib.parse.urlencode(
        {
            "product_id": pid,
            "product_version": pver,
            "module_id": mid,
            "module_version": mver,
            "filename": fname,
            "token": "",
            "signature": sig,
        }
    )
    return f"{ALLOWED_HOST}/getfile/firmware?{qs}"


def build_historical_module_download_url(
    secret: bytes | bytearray,
    product_id: str,
    module_id: str,
    module_version: str,
    filename: str,
) -> str:
    """Build a permanent signed /getfile/firmware URL for a historical module build."""
    return build_module_download_url(
        secret,
        product_id,
        "01.00.0000",
        module_id,
        module_version,
        filename,
    )


def prepare_downpath_path(
    secret: bytes | bytearray,
    product_id: str,
    module_id: str,
    module_version: str = "",
) -> str:
    """Build a signed /getfile/downpath request path."""
    pid = product_id.strip()
    mid = module_id.strip()
    mver = module_version.strip()
    if not pid or not mid:
        raise ValueError("product_id and module_id are required")
    sig = sign_md5(secret, pid, "01.00.0000", mid, mver, "")
    pid_q = urllib.parse.quote(pid, safe="")
    mid_q = urllib.parse.quote(mid, safe="")
    mver_q = urllib.parse.quote(mver, safe=".")
    return (
        f"/getfile/downpath?product_id={pid_q}&product_version=01.00.0000"
        f"&module_id={mid_q}&module_version={mver_q}&token=&signature={sig}"
    )


def prepare_downpath_batch(
    secret: bytes | bytearray,
    product_id: str,
    module_id: str,
    module_versions: list[str],
) -> list[tuple[str, str]]:
    """Build a batch of signed /getfile/downpath paths reusing the MD5 prefix."""
    pid = product_id.strip()
    mid = module_id.strip()
    if not pid or not mid:
        raise ValueError("product_id and module_id are required")
    prefix_md5 = hashlib.md5(usedforsecurity=False)
    prefix_md5.update(secret)
    prefix_md5.update(pid.encode("utf-8"))
    prefix_md5.update(b"01.00.0000")
    prefix_md5.update(mid.encode("utf-8"))
    pid_q = urllib.parse.quote(pid, safe="")
    mid_q = urllib.parse.quote(mid, safe="")
    url_prefix = (
        f"/getfile/downpath?product_id={pid_q}&product_version=01.00.0000"
        f"&module_id={mid_q}&module_version="
    )
    pairs: list[tuple[str, str]] = []
    for mver in module_versions:
        h = prefix_md5.copy()
        h.update(mver.encode("utf-8"))
        mver_q = urllib.parse.quote(mver, safe=".")
        pairs.append((mver, f"{url_prefix}{mver_q}&token=&signature={h.hexdigest()}"))
    return pairs


def _get_ssl_context() -> ssl.SSLContext:
    global _SHARED_SSL_CTX
    if _SHARED_SSL_CTX is None:
        with _SSL_CTX_LOCK:
            if _SHARED_SSL_CTX is None:
                _SHARED_SSL_CTX = ssl.create_default_context()
    return _SHARED_SSL_CTX


def _get_urllib_opener() -> urllib.request.OpenerDirector:
    global _SHARED_OPENER
    if _SHARED_OPENER is None:
        ctx = _get_ssl_context()
        with _SSL_CTX_LOCK:
            if _SHARED_OPENER is None:
                _SHARED_OPENER = urllib.request.build_opener(
                    urllib.request.HTTPSHandler(context=ctx)
                )
    return _SHARED_OPENER


@dataclass
class _BatchState:
    remaining: int
    errors: int
    lock: threading.Lock


class PersistentDownpathPool:
    """Shared pool of persistent keep-alive HTTPS connections for /getfile/downpath."""

    def __init__(
        self,
        hostname: str = ALLOWED_HOSTNAME,
        *,
        max_workers: int = 48,
        timeout: float = 10.0,
    ) -> None:
        self._hostname = hostname
        self._max_workers = max(1, max_workers)
        self._timeout = timeout
        self._ctx = _get_ssl_context()
        self._task_q: queue.Queue[
            tuple[str, str, list[tuple[str, str]], _BatchState, threading.Event] | None
        ] = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._stopped = False
        self._waf_event = threading.Event()

    def start(self) -> None:
        for i in range(self._max_workers):
            t = threading.Thread(
                target=self._worker_loop, daemon=True, name=f"dji-downpath-{i}"
            )
            t.start()
            self._threads.append(t)

    def _worker_loop(self) -> None:
        conn: http.client.HTTPSConnection | None = None
        headers = {"Connection": "keep-alive", "User-Agent": _USER_AGENT}
        try:
            while True:
                task = self._task_q.get()
                if task is None:
                    return
                key, path, hits_out, state, done_evt = task
                try:
                    if self._waf_event.is_set():
                        continue
                    for attempt in range(4):
                        if self._waf_event.is_set():
                            break
                        try:
                            if conn is None:
                                conn = http.client.HTTPSConnection(
                                    self._hostname,
                                    443,
                                    timeout=self._timeout,
                                    context=self._ctx,
                                )
                            conn.request("GET", path, headers=headers)
                            resp = conn.getresponse()
                            raw = resp.read()
                            if resp.status == 200 and (
                                b'"code":0' in raw or b'"code": 0' in raw
                            ):
                                data = json.loads(raw.decode("utf-8", "replace"))
                                if isinstance(data, dict) and data.get("code") == 0:
                                    url = str(data.get("url", "")).strip()
                                    if is_allowed_cdn_url(url):
                                        fname = urllib.parse.unquote(
                                            urllib.parse.urlparse(url).path.rsplit("/", 1)[-1]
                                        )
                                        if fname:
                                            hits_out.append((key, fname))
                            elif resp.status in (200, 403, 405, 429) and _is_waf_html(raw):
                                self._waf_event.set()
                                with state.lock:
                                    state.errors += 1
                            elif resp.status in _RETRYABLE_STATUSES and attempt < 3:
                                retry_after = (
                                    resp.getheader("Retry-After")
                                    if hasattr(resp, "getheader")
                                    else None
                                )
                                if resp.status >= 500 and conn is not None:
                                    try:
                                        conn.close()
                                    except OSError:
                                        pass
                                    conn = None
                                _retry_sleep(attempt, retry_after)
                                continue
                            elif resp.status != 200:
                                with state.lock:
                                    state.errors += 1
                            break
                        except (http.client.HTTPException, OSError, json.JSONDecodeError):
                            if conn is not None:
                                try:
                                    conn.close()
                                except OSError:
                                    pass
                                conn = None
                            if attempt == 3:
                                with state.lock:
                                    state.errors += 1
                finally:
                    with state.lock:
                        state.remaining -= 1
                        if state.remaining <= 0:
                            done_evt.set()
        finally:
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass

    def run_batch(self, pairs: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], int]:
        if not pairs:
            return [], 0
        hits_out: list[tuple[str, str]] = []
        done_evt = threading.Event()
        state = _BatchState(remaining=len(pairs), errors=0, lock=threading.Lock())
        for key, path in pairs:
            self._task_q.put((key, path, hits_out, state, done_evt))
        done_evt.wait()
        if self._waf_event.is_set():
            raise WAFBlockedError("WAF challenge returned by /getfile/downpath")
        return hits_out, state.errors

    def close(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        for _ in self._threads:
            self._task_q.put(None)
        for t in self._threads:
            t.join(timeout=2.0)

    def __enter__(self) -> PersistentDownpathPool:
        self.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


def _get_keepalive_bytes(path: str, timeout: float = 15.0) -> bytes:
    headers = {
        "Accept": "*/*",
        "User-Agent": _USER_AGENT,
        "Connection": "keep-alive",
    }
    conn: http.client.HTTPSConnection | None = getattr(_THREAD_LOCAL, "conn", None)
    last_exc: Exception | None = None
    for attempt in range(4):
        try:
            if conn is None:
                conn = http.client.HTTPSConnection(
                    ALLOWED_HOSTNAME, 443, timeout=timeout, context=_get_ssl_context()
                )
                _THREAD_LOCAL.conn = conn
            else:
                conn.timeout = timeout
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status in (200, 403, 405, 429) and _is_waf_html(raw):
                try:
                    conn.close()
                except OSError:
                    pass
                conn = None
                _THREAD_LOCAL.conn = None
                raise WAFBlockedError(
                    f"WAF challenge (HTTP {resp.status}) for {path.split('?', 1)[0]}"
                )
            if resp.status in _RETRYABLE_STATUSES and attempt < 3:
                retry_after = (
                    resp.getheader("Retry-After")
                    if hasattr(resp, "getheader")
                    else None
                )
                if resp.status >= 500:
                    try:
                        conn.close()
                    except OSError:
                        pass
                    conn = None
                    _THREAD_LOCAL.conn = None
                _retry_sleep(attempt, retry_after)
                continue
            if resp.status >= 400:
                raise DJIClientError(f"HTTP {resp.status} for {path.split('?', 1)[0]}")
            return raw
        except WAFBlockedError:
            raise
        except (http.client.HTTPException, OSError, TimeoutError) as exc:
            last_exc = exc
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
                conn = None
                _THREAD_LOCAL.conn = None
            if attempt == 3:
                raise DJIClientError(f"network error: {exc}") from exc
    raise DJIClientError(f"network error: {last_exc}")


def _extract_release_note(raw_note: object, preferred_lan: str) -> str:
    if isinstance(raw_note, str):
        return raw_note.strip()
    if isinstance(raw_note, dict):
        val = raw_note.get(preferred_lan)
        if isinstance(val, str) and val.strip():
            return val.strip()
        for alt in raw_note.values():
            if isinstance(alt, str) and alt.strip():
                return alt.strip()
    return ""


def _is_not_found_payload(obj: object) -> bool:
    if not isinstance(obj, dict):
        return False
    msg = str(obj.get("msg", "")).strip().lower()
    return "can't find" in msg or "not found" in msg


def fetch_release_list(
    product_id: str,
    *,
    lan: str = "zh_cn",
    secret: bytes | None = None,
    timeout: float = 15.0,
) -> list[RemoteRelease] | None:
    """Fetch official release list for a product.

    Returns ``None`` if DJI reports no firmware exists for the product.
    """
    sec = get_secret() if secret is None else secret
    pid = product_id.strip()
    sig = sign_md5(sec, pid, "")
    qs = urllib.parse.urlencode(
        {"product_id": pid, "token": "", "lan": lan, "signature": sig}
    )
    raw = _get_keepalive_bytes(f"/getfile/getallfile?{qs}", timeout=timeout)
    if _is_waf_html(raw):
        raise WAFBlockedError(f"WAF challenge returned for {pid}; stop and retry later")
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise DJIClientError(f"invalid JSON for {pid}") from exc

    if isinstance(data, dict):
        if _is_not_found_payload(data):
            return None
        msg = str(data.get("msg", "")).strip() or "unknown server error"
        raise DJIClientError(f"server error for {pid}: {msg}")

    if not isinstance(data, list):
        raise DJIClientError(f"unexpected response shape for {pid}")

    dedup: dict[str, RemoteRelease] = {}
    for entry in data:
        if not isinstance(entry, dict):
            continue
        pver = str(entry.get("product_version") or "").strip()
        if not pver:
            continue
        released_time = str(entry.get("released_time") or "").strip()
        flow_raw = entry.get("flow")
        flow = "" if flow_raw is None else str(flow_raw).strip()
        note = _extract_release_note(entry.get("release_note"), lan)
        existing = dedup.get(pver)
        if existing is None or (released_time, note) > (existing.released_time, existing.release_note):
            dedup[pver] = RemoteRelease(
                product_version=pver,
                released_time=released_time,
                flow=flow,
                release_note=note,
            )

    items = list(dedup.values())
    items.sort(key=lambda r: (r.released_time, r.product_version), reverse=True)
    return items


def parse_manifest_bytes(
    raw: bytes,
    product_id: str,
    product_version: str,
    final_url: str = "",
) -> ParsedManifest:
    """Parse XML manifest embedded in a DJI .cfg.sig binary payload."""
    if _is_waf_html(raw):
        raise WAFBlockedError(f"WAF challenge returned for manifest {product_id} {product_version}")
    if raw.lstrip().startswith(b"{"):
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
            msg = str(obj.get("msg", "")).strip() if isinstance(obj, dict) else ""
        except json.JSONDecodeError:
            msg = ""
        raise DJIClientError(
            f"manifest error for {product_id} {product_version}: {msg or 'server error'}"
        )

    xml_start = raw.find(b"<?xml")
    if xml_start == -1:
        xml_start = raw.find(b"<dji")
    xml_end = raw.rfind(b"</dji>")
    if xml_start == -1 or xml_end == -1 or xml_end <= xml_start:
        raise DJIClientError(f"missing XML manifest for {product_id} {product_version}")

    xml_text = raw[xml_start : xml_end + len(b"</dji>")].decode("utf-8", errors="replace")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise DJIClientError(
            f"XML parse error for {product_id} {product_version}: {exc}"
        ) from exc

    device_el = root.find("./device")
    device_id = (
        device_el.attrib.get("id", product_id).strip()
        if device_el is not None
        else product_id
    ) or product_id

    release_el = root.find(".//release")
    pver = (
        release_el.attrib.get("version", product_version).strip()
        if release_el is not None
        else product_version
    ) or product_version
    from_date = release_el.attrib.get("from", "").strip() if release_el is not None else ""
    expire_date = release_el.attrib.get("expire", "").strip() if release_el is not None else ""
    antirollback = (
        release_el.attrib.get("antirollback", "").strip() if release_el is not None else ""
    )

    cfg_filename = ""
    if final_url:
        tail = urllib.parse.unquote(urllib.parse.urlparse(final_url).path.rsplit("/", 1)[-1])
        if tail.endswith(".cfg.sig"):
            cfg_filename = tail
    if not cfg_filename:
        cfg_filename = f"{device_id}_0000_v{pver}.pro.cfg.sig"

    modules: list[ParsedModule] = []
    for mod in root.findall(".//module"):
        fname = (mod.text or "").strip()
        if not fname:
            continue
        size_raw = mod.attrib.get("size", "0").strip()
        try:
            size_val = int(size_raw)
        except ValueError:
            size_val = 0
        modules.append(
            ParsedModule(
                module_id=mod.attrib.get("id", "").strip(),
                name=mod.attrib.get("name", "").strip(),
                version=mod.attrib.get("version", "").strip(),
                size=size_val,
                md5=mod.attrib.get("md5", "").strip().lower(),
                filename=fname,
                group=mod.attrib.get("group", "").strip(),
            )
        )

    return ParsedManifest(
        device_id=device_id,
        product_version=pver,
        from_date=from_date,
        expire_date=expire_date,
        antirollback=antirollback,
        cfg_filename=cfg_filename,
        modules=tuple(modules),
    )


def fetch_manifest(
    product_id: str,
    product_version: str,
    *,
    secret: bytes | None = None,
    timeout: float = 20.0,
) -> ParsedManifest:
    """Download and parse the .cfg.sig XML manifest for a specific release."""
    sec = get_secret() if secret is None else secret
    url = build_manifest_download_url(sec, product_id, product_version)
    req = urllib.request.Request(
        url,
        headers={"Accept": "*/*", "User-Agent": _USER_AGENT},
    )
    opener = _get_urllib_opener()
    last_exc: Exception | None = None
    for attempt in range(4):
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                final_url = resp.geturl()
            return parse_manifest_bytes(raw, product_id, product_version, final_url)
        except urllib.error.HTTPError as exc:
            if exc.code in _RETRYABLE_STATUSES and attempt < 3:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                _retry_sleep(attempt, retry_after)
                continue
            raise DJIClientError(
                f"HTTP {exc.code} fetching manifest for {product_id} {product_version}"
            ) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            last_exc = exc
            if attempt == 3:
                raise DJIClientError(
                    f"network error fetching manifest for {product_id} {product_version}: {exc}"
                ) from exc
    raise DJIClientError(
        f"failed fetching manifest for {product_id} {product_version}: {last_exc}"
    )

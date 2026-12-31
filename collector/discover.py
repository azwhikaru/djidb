"""Read-only product ID discovery helper from DJI downloads & optional Assistant 2 DLL."""

from __future__ import annotations

from pathlib import Path
import re
import struct
import urllib.request

from .products import DJI_PRODUCT_BY_ID

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_SLUG_SEARCH_RE = re.compile(
    r'data-search-name="([^"]+)"\s+data-search-url="/(?:cn/)?downloads/products/([^"]+)"'
)
_FW_PREFIX_RE = re.compile(r"^([a-z0-9]+)_[0-9]{4}_v[0-9.]+\.pro\.(?:fw|cfg)\.sig$", re.I)
_ZIP_URL_RE = re.compile(r'https://[^"\'\s<>\\]+?\.zip', re.I)
_DLL_ID_RE = re.compile(
    rb"\b((?:wa|wm|pm|ea|ep|gd|rc|rm|zv|gl|gp|ag|ac|hg|ta|za|lt|df|dy|cr|oq|ow|tp|ec|eb|xw|dm)[0-9]{3,4}[a-z]?)\b"
)

DEFAULT_ASSISTANT_DLL = Path(
    r"C:\Program Files (x86)\DJI Product\DJI Assistant 2 (Consumer Drones Series)"
    r"\DJIEngine\DJIServices\DJIUavService.dll"
)


def _fetch_text(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _peek_zip_product_ids(url: str, timeout: float = 12.0) -> set[str]:
    req = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Range": "bytes=-8192"}
    )
    tail = urllib.request.urlopen(req, timeout=timeout).read()
    pids: set[str] = set()
    idx = 0
    while True:
        pos = tail.find(b"PK\x01\x02", idx)
        if pos == -1 or pos + 46 > len(tail):
            break
        nlen = struct.unpack_from("<H", tail, pos + 28)[0]
        if pos + 46 + nlen <= len(tail):
            fname = tail[pos + 46 : pos + 46 + nlen].decode("utf-8", "replace")
            m = _FW_PREFIX_RE.match(fname.rsplit("/", 1)[-1])
            if m:
                pids.add(m.group(1).lower())
        idx = pos + 46
    return pids


def discover_products(
    *,
    peek_zips: bool = False,
    dll_path: Path | None = DEFAULT_ASSISTANT_DLL,
) -> dict[str, object]:
    """Discover DJI product slugs and candidate internal product_ids not yet in DJI_PRODUCTS."""
    known_ids = set(DJI_PRODUCT_BY_ID.keys())
    known_slugs = {p.dji_slug for p in DJI_PRODUCT_BY_ID.values() if p.dji_slug}

    slugs: dict[str, str] = {}
    html = _fetch_text("https://www.dji.com/downloads", timeout=20.0)
    for name, slug in _SLUG_SEARCH_RE.findall(html):
        slugs.setdefault(slug, name)

    zip_discovered: dict[str, list[str]] = {}
    if peek_zips:
        for slug in sorted(slugs.keys()):
            if not any(k in slug for k in ("matrice", "dock", "flycart", "agras", "t100", "t70")):
                continue
            try:
                phtml = _fetch_text(f"https://www.dji.com/downloads/products/{slug}")
                for u in sorted(set(_ZIP_URL_RE.findall(phtml))):
                    low = u.lower()
                    if any(skip in low for skip in ("assistant", "installer", "driver", "lut", "sdk", "tool")):
                        continue
                    try:
                        found = _peek_zip_product_ids(u)
                        for pid in sorted(found):
                            if pid not in known_ids:
                                zip_discovered.setdefault(pid, []).append(slug)
                    except Exception:
                        pass
            except Exception:
                pass

    dll_new: list[str] = []
    if dll_path is not None and dll_path.is_file():
        data = dll_path.read_bytes()
        for m in _DLL_ID_RE.findall(data):
            pid = m.decode("ascii", errors="ignore").lower()
            if pid not in known_ids:
                dll_new.append(pid)
        dll_new = sorted(set(dll_new))

    unmapped_slugs = sorted(s for s in slugs if s not in known_slugs)
    return {
        "known_products": len(known_ids),
        "official_download_slugs": len(slugs),
        "zip_discovered_new_ids": zip_discovered,
        "dll_new_candidate_ids_count": len(dll_new),
        "dll_new_candidate_ids_sample": dll_new[:40],
        "unmapped_slugs_count": len(unmapped_slugs),
    }

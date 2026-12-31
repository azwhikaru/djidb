"""Official uniform DJI product thumbnail collector with local SQLite caching."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from .db import FirmwareDB
from .products import DJIProduct, DJI_PRODUCTS

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_IMAGES_CACHE_DIR = REPO_ROOT / "data" / "images"
DEFAULT_PUBLIC_IMAGES_DIR = REPO_ROOT / "web" / "public" / "images"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_SLUG_SEARCH_RE = re.compile(
    r'data-search-url="/(?:cn/)?downloads/products/([^"]+)"'
)
_THUMB_180_RE = re.compile(
    r'https://www-cdn\.djiits\.com/cms/uploads/[a-zA-Z0-9_-]+@180\*180\.(?:png|webp|jpg)'
)
_THUMB_ANY_RE = re.compile(
    r'https://www-cdn\.djiits\.com/cms/uploads/[a-zA-Z0-9_@*-]+\.(?:png|webp|jpg)'
)


@dataclass(frozen=True)
class ImageSyncStats:
    total_products: int
    cached_skipped: int
    downloaded: int
    synced_to_public: int
    missing: int
    errors: int


def _normalize_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _fetch_text(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _fetch_bytes(url: str, timeout: float = 15.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _find_ffmpeg() -> str | None:
    env_exe = os.environ.get("FFMPEG_PATH")
    if env_exe and Path(env_exe).is_file():
        return env_exe
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    candidate = Path(r"D:\ffmpeg\bin\ffmpeg.exe")
    if candidate.is_file():
        return str(candidate)
    return None


def _convert_to_uniform_webp(raw_bytes: bytes, dest_webp: Path, ffmpeg_exe: str | None) -> bool:
    dest_webp.parent.mkdir(parents=True, exist_ok=True)
    if not ffmpeg_exe:
        return False
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tf.write(raw_bytes)
        tmp_in = Path(tf.name)
    tmp_out = dest_webp.with_name(dest_webp.name + ".tmp.webp")
    try:
        proc = subprocess.run(
            [
                ffmpeg_exe,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(tmp_in),
                "-vf",
                "scale=128:128:force_original_aspect_ratio=decrease,"
                "pad=128:128:(ow-iw)/2:(oh-ih)/2:color=0x00000000",
                "-c:v",
                "libwebp",
                "-q:v",
                "78",
                str(tmp_out),
            ],
            check=False,
            capture_output=True,
        )
        if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
            tmp_out.unlink(missing_ok=True)
            return False
        tmp_out.replace(dest_webp)
        return True
    finally:
        tmp_in.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)


def _fetch_official_slug_set() -> set[str]:
    html = _fetch_text("https://www.dji.com/downloads", timeout=20.0)
    return set(_SLUG_SEARCH_RE.findall(html))


def _resolve_slug(product: DJIProduct, available_slugs: set[str]) -> str | None:
    if product.dji_slug:
        if not available_slugs or product.dji_slug in available_slugs:
            return product.dji_slug
    candidates = [product.name, *product.aliases]
    for cand in candidates:
        s = _normalize_slug(cand)
        if s in available_slugs:
            return s
        for prefix in ("dji-", "osmo-", "zenmuse-", "agras-", "ronin-"):
            if f"{prefix}{s}" in available_slugs:
                return f"{prefix}{s}"
    return None


def _extract_product_thumb_url(slug: str) -> str | None:
    url = f"https://www.dji.com/downloads/products/{slug}"
    html = _fetch_text(url, timeout=15.0)
    m = _THUMB_180_RE.search(html)
    if m:
        return m.group(0)
    for alt in _THUMB_ANY_RE.findall(html):
        if "icon" not in alt.lower() and "avatar" not in alt.lower():
            return alt
    return None


def _sync_to_public(src: Path, dst: Path) -> bool:
    if not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and dst.stat().st_size == src.stat().st_size:
        if dst.read_bytes() == src.read_bytes():
            return False
    shutil.copyfile(src, dst)
    return True


def sync_product_images(
    db: FirmwareDB,
    *,
    cache_dir: Path | str = DEFAULT_IMAGES_CACHE_DIR,
    public_dir: Path | str = DEFAULT_PUBLIC_IMAGES_DIR,
    workers: int = 12,
    force: bool = False,
) -> ImageSyncStats:
    """Download, normalize (128x128 WebP), cache, and copy official DJI product thumbnails."""
    cache_path = Path(cache_dir)
    public_path = Path(public_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    public_path.mkdir(parents=True, exist_ok=True)

    ffmpeg_exe = _find_ffmpeg()
    if not ffmpeg_exe:
        print("[images] warning: ffmpeg not found; skipping WebP conversion", file=sys.stderr)

    # Determine which products actually need network fetching
    to_fetch: list[DJIProduct] = []
    cached_skipped = 0
    synced_to_public = 0

    for prod in DJI_PRODUCTS:
        local_webp = cache_path / f"{prod.product_id}.webp"
        rec = db.get_product_image(prod.product_id)
        slug_matches = not prod.dji_slug or (
            rec is not None and rec.get("slug") == prod.dji_slug
        )
        if not force and rec is not None and slug_matches and local_webp.is_file():
            cached_skipped += 1
            if _sync_to_public(local_webp, public_path / local_webp.name):
                synced_to_public += 1
        else:
            to_fetch.append(prod)

    if not to_fetch:
        print(
            f"[images] all {cached_skipped} cached images ready "
            f"(synced={synced_to_public}, downloaded=0)"
        )
        return ImageSyncStats(
            total_products=len(DJI_PRODUCTS),
            cached_skipped=cached_skipped,
            downloaded=0,
            synced_to_public=synced_to_public,
            missing=0,
            errors=0,
        )

    print(f"[images] resolving official thumbnails for {len(to_fetch)} products...")
    try:
        available_slugs = _fetch_official_slug_set()
        print(f"[images] loaded {len(available_slugs)} official DJI download slugs")
    except Exception as exc:
        print(f"[images] failed to fetch DJI slug index: {exc}", file=sys.stderr)
        return ImageSyncStats(
            total_products=len(DJI_PRODUCTS),
            cached_skipped=cached_skipped,
            downloaded=0,
            synced_to_public=synced_to_public,
            missing=len(to_fetch),
            errors=1,
        )

    prod_slugs: dict[str, str] = {}
    unique_slugs: set[str] = set()
    missing = 0
    for prod in to_fetch:
        slug = _resolve_slug(prod, available_slugs)
        if slug:
            prod_slugs[prod.product_id] = slug
            unique_slugs.add(slug)
        else:
            missing += 1

    # Fetch each unique slug page ONCE
    slug_to_img_url: dict[str, str] = {}
    errors = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(_extract_product_thumb_url, slug): slug for slug in sorted(unique_slugs)}
        for fut in as_completed(futs):
            slug = futs[fut]
            try:
                img_url = fut.result()
                if img_url:
                    slug_to_img_url[slug] = img_url
            except (urllib.error.HTTPError, urllib.error.URLError, OSError):
                errors += 1

    # Download each unique image URL ONCE
    unique_img_urls = sorted(set(slug_to_img_url.values()))
    url_to_bytes: dict[str, bytes] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs2 = {pool.submit(_fetch_bytes, u): u for u in unique_img_urls}
        for fut in as_completed(futs2):
            u = futs2[fut]
            try:
                url_to_bytes[u] = fut.result()
            except Exception:
                errors += 1

    downloaded = 0
    for prod in to_fetch:
        slug = prod_slugs.get(prod.product_id)
        if not slug:
            continue
        img_url = slug_to_img_url.get(slug)
        if not img_url:
            missing += 1
            continue
        raw = url_to_bytes.get(img_url)
        if not raw:
            missing += 1
            continue
        dest = cache_path / f"{prod.product_id}.webp"
        if _convert_to_uniform_webp(raw, dest, ffmpeg_exe):
            digest = hashlib.sha256(dest.read_bytes()).hexdigest()
            db.upsert_product_image(prod.product_id, img_url, slug, digest)
            downloaded += 1
            if _sync_to_public(dest, public_path / dest.name):
                synced_to_public += 1
        else:
            errors += 1

    db.commit()
    stats = ImageSyncStats(
        total_products=len(DJI_PRODUCTS),
        cached_skipped=cached_skipped,
        downloaded=downloaded,
        synced_to_public=synced_to_public,
        missing=missing,
        errors=errors,
    )
    print(
        f"[images] done | total={stats.total_products} cached={stats.cached_skipped} "
        f"downloaded={stats.downloaded} synced={stats.synced_to_public} "
        f"missing={stats.missing} errors={stats.errors}"
    )
    return stats

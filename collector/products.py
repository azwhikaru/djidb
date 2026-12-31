"""Comprehensive catalog of DJI products loaded from standalone products.json."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path


PRODUCTS_JSON_PATH = Path(__file__).resolve().parent.parent / "products.json"


@dataclass(frozen=True)
class DJIProduct:
    product_id: str
    name: str
    series: str
    aliases: tuple[str, ...] = ()
    dji_slug: str = ""
    seed_versions: tuple[tuple[str, str], ...] = ()
    seed_modules: tuple[tuple[str, str], ...] = ()


def load_products(
    path: Path | str = PRODUCTS_JSON_PATH,
) -> tuple[tuple[DJIProduct, ...], tuple[str, ...]]:
    """Load and validate DJI product definitions from a standalone JSON file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("products.json root must be an object")

    raw_products = raw.get("products")
    if not isinstance(raw_products, list):
        raise ValueError("products.json 'products' must be a list")

    raw_series_order = raw.get("seriesOrder", [])
    if not isinstance(raw_series_order, list) or not all(
        isinstance(s, str) and s.strip() for s in raw_series_order
    ):
        raise ValueError("products.json 'seriesOrder' must be a list of non-empty strings")

    products: list[DJIProduct] = []
    seen_ids: set[str] = set()
    extra_series: list[str] = []

    for idx, entry in enumerate(raw_products):
        if not isinstance(entry, dict):
            raise ValueError(f"products[{idx}] must be an object")
        pid = str(entry.get("id", "")).strip()
        name = str(entry.get("name", "")).strip()
        series = str(entry.get("series", "")).strip()
        if not pid or not name or not series:
            raise ValueError(f"products[{idx}] requires non-empty 'id', 'name', and 'series'")

        pid_key = pid.lower()
        if pid_key in seen_ids:
            raise ValueError(f"duplicate product id in products.json: {pid}")
        seen_ids.add(pid_key)

        aliases_raw = entry.get("aliases", [])
        if not isinstance(aliases_raw, list) or not all(isinstance(a, str) for a in aliases_raw):
            raise ValueError(f"products[{idx}].aliases must be a list of strings")

        dji_slug = str(entry.get("djiSlug", "")).strip()

        seed_versions_raw = entry.get("seedVersions", [])
        if not isinstance(seed_versions_raw, list):
            raise ValueError(f"products[{idx}].seedVersions must be a list")
        seed_versions: list[tuple[str, str]] = []
        for sv in seed_versions_raw:
            if not isinstance(sv, dict):
                raise ValueError(f"products[{idx}].seedVersions entries must be objects")
            ver = str(sv.get("version", "")).strip()
            dt = str(sv.get("date", "")).strip()
            if not ver:
                raise ValueError(f"products[{idx}].seedVersions entry missing 'version'")
            seed_versions.append((ver, dt))

        seed_modules_raw = entry.get("seedModules", [])
        if not isinstance(seed_modules_raw, list):
            raise ValueError(f"products[{idx}].seedModules must be a list")
        seed_modules: list[tuple[str, str]] = []
        for sm in seed_modules_raw:
            if not isinstance(sm, dict):
                raise ValueError(f"products[{idx}].seedModules entries must be objects")
            mid = str(sm.get("id", "")).strip()
            mname = str(sm.get("name", "")).strip()
            if not mid:
                raise ValueError(f"products[{idx}].seedModules entry missing 'id'")
            seed_modules.append((mid, mname))

        products.append(
            DJIProduct(
                product_id=pid,
                name=name,
                series=series,
                aliases=tuple(aliases_raw),
                dji_slug=dji_slug,
                seed_versions=tuple(seed_versions),
                seed_modules=tuple(seed_modules),
            )
        )
        extra_series.append(series)

    series_order = tuple(dict.fromkeys([*(s.strip() for s in raw_series_order), *extra_series]))
    return tuple(products), series_order


DJI_PRODUCTS, SERIES_ORDER = load_products()
DJI_PRODUCT_BY_ID: dict[str, DJIProduct] = {p.product_id.lower(): p for p in DJI_PRODUCTS}

import csv
import io
import json
from pathlib import Path
from statistics import median

import requests

from config import (
    MIN_RESALE_MATCH_RATIO,
    MIN_RESALE_SALES_RATIO,
    RESALE_DATASET_ID,
    RESALE_WINDOW_MONTHS,
    make_id,
)
from fetch import _api_get, _download_url

SQFT_PER_SQM = 10.7639

# HDB's resale name -> the unit-count key in transform.py, in the same display order.
FLAT_TYPES = {
    "1 ROOM": "1room",
    "2 ROOM": "2room",
    "3 ROOM": "3room",
    "4 ROOM": "4room",
    "5 ROOM": "5room",
    "EXECUTIVE": "exec",
    "MULTI-GENERATION": "multigen",
}


def fetch_sales(session: requests.Session) -> list[dict]:
    url = _download_url(session, RESALE_DATASET_ID)
    # utf-8-sig for the same reason as fetch_blocks: a BOM would corrupt the first column name.
    text = _api_get(session, url).content.decode("utf-8-sig")
    sales = []
    for row in csv.DictReader(io.StringIO(text)):
        flat_type = FLAT_TYPES.get(row["flat_type"])
        if flat_type is None:
            raise ValueError(f"unknown resale flat type: {row['flat_type']!r}")
        sales.append(
            {
                "month": row["month"],
                "id": make_id(row["block"], row["street_name"]),
                "flat_type": flat_type,
                "price": float(row["resale_price"]),
                "sqm": float(row["floor_area_sqm"]),
            }
        )
    if not sales:
        raise ValueError("the resale dataset has no sales")
    return sales


def _month_number(month: str) -> int:
    year, number = month.split("-")
    return int(year) * 12 + int(number)


def in_window(sales: list[dict]) -> list[dict]:
    """The sales of the last RESALE_WINDOW_MONTHS, counted back from the newest one."""
    # Not from today, so the same download always gives the same prices.
    newest = max(_month_number(s["month"]) for s in sales)
    return [s for s in sales if _month_number(s["month"]) > newest - RESALE_WINDOW_MONTHS]


def median_prices(sales: list[dict]) -> dict[str, dict[str, dict[str, int]]]:
    """Median price, median price per square foot, and sales count by block id and flat type."""
    grouped: dict[str, dict[str, list[dict]]] = {}
    for sale in sales:
        grouped.setdefault(sale["id"], {}).setdefault(sale["flat_type"], []).append(sale)
    return {
        block_id: {
            flat_type: {
                "price": round(median(s["price"] for s in by_type[flat_type])),
                "psf": round(
                    median(s["price"] / (s["sqm"] * SQFT_PER_SQM) for s in by_type[flat_type])
                ),
                "sales": len(by_type[flat_type]),
            }
            for flat_type in FLAT_TYPES.values()
            if flat_type in by_type
        }
        for block_id, by_type in grouped.items()
    }


def check_matched(sales: list[dict], block_ids: set[str]) -> None:
    matched = sum(s["id"] in block_ids for s in sales)
    if matched < len(sales) * MIN_RESALE_MATCH_RATIO:
        raise RuntimeError(
            f"Only {matched} of {len(sales)} resale sales match a block "
            f"(minimum {MIN_RESALE_MATCH_RATIO:.0%}). "
            "Check whether either dataset changed how it writes addresses."
        )


def load_live_sales_count(app_data_dir: Path) -> int:
    """The sales behind the live medians; 0 if there are none yet."""
    return sum(
        entry["sales"]
        for shard in (Path(app_data_dir) / "block-details").glob("*.json")
        for block in json.loads(shard.read_text(encoding="utf-8")).values()
        for entry in block.get("resale_by_type", {}).values()
    )


def check_sales_count(new_count: int, live_count: int) -> None:
    # The newest month can't show a truncated download: the file isn't strictly in month order.
    if new_count < live_count * MIN_RESALE_SALES_RATIO:
        raise RuntimeError(
            f"Refusing to use {new_count} resale sales over the {live_count} live ones "
            f"(minimum {MIN_RESALE_SALES_RATIO:.0%}). Check the resale download."
        )

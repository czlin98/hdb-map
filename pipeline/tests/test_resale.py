import json

import pytest
import requests
import responses

import config
from resale import (
    check_matched,
    check_sales_count,
    fetch_sales,
    in_window,
    load_live_sales_count,
    median_prices,
)

_BASE = f"{config.DATASETS_API_BASE}/{config.RESALE_DATASET_ID}"
_CSV_URL = "https://download.example.com/resale.csv"
_HEADER = "month,town,flat_type,block,street_name,storey_range,floor_area_sqm,resale_price"


def _mock_csv(*rows):
    responses.add(responses.GET, f"{_BASE}/initiate-download", json={}, status=201)
    responses.add(responses.GET, f"{_BASE}/poll-download", json={"data": {"url": _CSV_URL}})
    body = "\ufeff" + "\n".join([_HEADER, *rows]) + "\n"
    responses.add(responses.GET, _CSV_URL, body=body.encode("utf-8"))


def _sale(month="2026-12", block_id="1-a-rd", flat_type="4room", price=500000.0, sqm=100.0):
    return {"month": month, "id": block_id, "flat_type": flat_type, "price": price, "sqm": sqm}


@responses.activate
def test_fetch_builds_the_block_id_and_flat_type_key():
    _mock_csv("2026-12,ANG MO KIO,4 ROOM,123A,ANG MO KIO AVE 3,01 TO 03,92.00,550000")
    assert fetch_sales(requests.Session()) == [
        _sale(block_id="123a-ang-mo-kio-ave-3", price=550000.0, sqm=92.0)
    ]


@responses.activate
def test_fetch_raises_on_an_unknown_flat_type():
    _mock_csv("2026-12,ANG MO KIO,6 ROOM,123,ANG MO KIO AVE 3,01 TO 03,92,550000")
    with pytest.raises(ValueError, match="6 ROOM"):
        fetch_sales(requests.Session())


@responses.activate
def test_fetch_raises_when_there_are_no_sales():
    _mock_csv()
    with pytest.raises(ValueError, match="no sales"):
        fetch_sales(requests.Session())


def test_window_is_24_months_ending_at_the_newest_month_in_any_row_order():
    sales = [_sale(m) for m in ("2026-03", "2024-04", "2024-03", "2025-12")]
    assert [s["month"] for s in in_window(sales)] == ["2026-03", "2024-04", "2025-12"]


def test_medians_are_per_block_and_flat_type_in_display_order():
    prices = median_prices(
        [
            _sale(price=500000, sqm=100),
            _sale(price=700000, sqm=100),
            _sale(price=540000, sqm=90),
            _sale(flat_type="3room", price=400000, sqm=67),
            _sale(block_id="2-a-rd", flat_type="exec", price=900000, sqm=140),
        ]
    )
    assert prices == {
        "1-a-rd": {
            "3room": {"price": 400000, "psf": 555, "sales": 1},
            "4room": {"price": 540000, "psf": 557, "sales": 3},
        },
        "2-a-rd": {"exec": {"price": 900000, "psf": 597, "sales": 1}},
    }
    assert list(prices["1-a-rd"]) == ["3room", "4room"]


def test_medians_are_whole_dollars():
    (entry,) = median_prices([_sale(price=500000), _sale(price=500001)])["1-a-rd"].values()
    assert isinstance(entry["price"], int)
    assert isinstance(entry["psf"], int)


def test_check_matched_allows_a_few_demolished_blocks():
    check_matched([_sale()] * 99 + [_sale(block_id="gone")], {"1-a-rd"})


def test_check_matched_rejects_a_broken_join():
    with pytest.raises(RuntimeError, match="98 of 100"):
        check_matched([_sale()] * 98 + [_sale(block_id="gone")] * 2, {"1-a-rd"})


def _write_shard(data_dir, name, blocks):
    shard_dir = data_dir / "block-details"
    shard_dir.mkdir(parents=True, exist_ok=True)
    (shard_dir / f"{name}.json").write_text(json.dumps(blocks))


def test_live_sales_count_adds_up_every_shard(tmp_path):
    entry = {"price": 1, "psf": 1, "sales": 3}
    _write_shard(tmp_path, "a", {"x": {"resale_by_type": {"3room": entry, "4room": entry}}})
    _write_shard(tmp_path, "b", {"y": {"resale_by_type": {"exec": entry}}, "z": {}})
    assert load_live_sales_count(tmp_path) == 9


def test_live_sales_count_is_zero_before_the_first_run(tmp_path):
    assert load_live_sales_count(tmp_path) == 0


def test_check_sales_count_allows_a_slower_market():
    check_sales_count(900, 1000)


def test_check_sales_count_rejects_a_truncated_download():
    with pytest.raises(RuntimeError, match="899 resale"):
        check_sales_count(899, 1000)


def test_check_sales_count_skips_when_nothing_is_live():
    check_sales_count(1, 0)

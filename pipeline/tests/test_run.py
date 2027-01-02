import csv
import json

import pytest
import responses
from responses import matchers

import config
import fetch
import geocode
import run as run_module
import stations

_INIT_URL = f"{config.DATASETS_API_BASE}/{config.RESOURCE_ID}/initiate-download"
_POLL_URL = f"{config.DATASETS_API_BASE}/{config.RESOURCE_ID}/poll-download"
_CSV_URL = "https://download.example.com/hdb.csv"
_EXITS_BASE = f"{config.DATASETS_API_BASE}/{config.EXITS_DATASET_ID}"
_EXITS_URL = "https://download.example.com/exits.geojson"
_RESALE_BASE = f"{config.DATASETS_API_BASE}/{config.RESALE_DATASET_ID}"
_RESALE_URL = "https://download.example.com/resale.csv"


def _mock_resale():
    responses.add(responses.GET, f"{_RESALE_BASE}/initiate-download", json={}, status=201)
    responses.add(
        responses.GET, f"{_RESALE_BASE}/poll-download", json={"data": {"url": _RESALE_URL}}
    )
    body = (
        "month,flat_type,block,street_name,floor_area_sqm,resale_price\n"
        "2026-09,3 ROOM,123,ANG MO KIO AVE 3,67,400000\n"
    )
    responses.add(responses.GET, _RESALE_URL, body=body)


def _mock_stations():
    # Register before the geocode mocks: those match any query, and responses serves the first
    # registered match, so the station lookups must find their own first.
    responses.add(responses.GET, f"{_EXITS_BASE}/initiate-download", json={}, status=201)
    responses.add(responses.GET, f"{_EXITS_BASE}/poll-download", json={"data": {"url": _EXITS_URL}})
    exit_a = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [103.849, 1.369]},
        "properties": {"STATION_NA": "ANG MO KIO MRT STATION", "EXIT_CODE": "Exit A"},
    }
    responses.add(
        responses.GET, _EXITS_URL, json={"type": "FeatureCollection", "features": [exit_a]}
    )
    for query, results in [
        ("ANG MO KIO MRT STATION", [{"SEARCHVAL": "ANG MO KIO MRT STATION (NS16)"}]),
        ("ANG MO KIO LRT STATION", []),
    ]:
        responses.add(
            responses.GET,
            config.ONEMAP_SEARCH_URL,
            match=[matchers.query_param_matcher({"searchVal": query}, strict_match=False)],
            json={"found": len(results), "totalNumPages": 1, "results": results},
        )


@responses.activate
def test_run_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("ONEMAP_EMAIL", "e@x.com")
    monkeypatch.setenv("ONEMAP_PASSWORD", "pw")
    monkeypatch.setattr(config, "APP_DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "FAILED_BLOCKS_PATH", tmp_path / "failed_blocks.csv")
    monkeypatch.setattr(geocode.time, "sleep", lambda *_: None)
    monkeypatch.setattr(fetch.time, "sleep", lambda *_: None)
    monkeypatch.setattr(stations.time, "sleep", lambda *_: None)
    monkeypatch.setattr(run_module, "today_sgt", lambda: "2026-10-01")
    monkeypatch.setenv("RUN_SUMMARY_PATH", str(tmp_path / "summary.json"))

    responses.add(responses.POST, config.ONEMAP_TOKEN_URL, json={"access_token": "tok"}, status=200)
    responses.add(
        responses.GET,
        _INIT_URL,
        json={"code": 0, "data": {"message": "ok"}, "errorMsg": ""},
        status=201,
    )
    responses.add(
        responses.GET,
        _POLL_URL,
        json={"code": 0, "data": {"status": "READY", "url": _CSV_URL}, "errorMsg": ""},
        status=200,
    )
    _cols = [
        "blk_no",
        "street",
        "residential",
        "bldg_contract_town",
        "year_completed",
        "max_floor_lvl",
        "total_dwelling_units",
        "3room_sold",
    ]
    _csv_body = (
        ",".join(_cols)
        + "\n"
        + "123,ANG MO KIO AVE 3,Y,AMK,1978,12,200,40\n"
        + "999,NOWHERE RD,Y,AMK,,,,\n"
        + "555,ANG MO KIO AVE 3,Y,AMK,,12,200,40\n"
    )
    responses.add(responses.GET, _CSV_URL, body=_csv_body, status=200)
    _mock_stations()
    _mock_resale()
    # Block 123 matches; 999 has no results; 555 geocodes but has no year, so transform skips it.
    responses.add(
        responses.GET,
        config.ONEMAP_SEARCH_URL,
        json={
            "found": 1,
            "results": [
                {
                    "BLK_NO": "123",
                    "ROAD_NAME": "ANG MO KIO AVENUE 3",
                    "POSTAL": "560123",
                    "LATITUDE": "1.36",
                    "LONGITUDE": "103.84",
                }
            ],
        },
        status=200,
    )
    responses.add(
        responses.GET, config.ONEMAP_SEARCH_URL, json={"found": 0, "results": []}, status=200
    )
    responses.add(
        responses.GET,
        config.ONEMAP_SEARCH_URL,
        json={
            "found": 1,
            "results": [
                {
                    "BLK_NO": "555",
                    "ROAD_NAME": "ANG MO KIO AVENUE 3",
                    "POSTAL": "560555",
                    "LATITUDE": "1.37",
                    "LONGITUDE": "103.85",
                }
            ],
        },
        status=200,
    )

    run_module.run()

    index = json.loads((tmp_path / "data" / "index.geojson").read_text())
    assert len(index["features"]) == 1
    assert index["features"][0]["properties"]["id"] == "123-ang-mo-kio-ave-3"
    assert index["features"][0]["properties"]["station_distance"] > 0

    shard = json.loads((tmp_path / "data" / "block-details" / "ang-mo-kio.json").read_text())
    assert shard["123-ang-mo-kio-ave-3"]["resale_by_type"] == {
        "3room": {"price": 400000, "psf": 555, "sales": 1}
    }

    station_file = json.loads((tmp_path / "data" / "stations.geojson").read_text())
    assert [f["properties"] for f in station_file["features"]] == [
        {"kind": "station", "id": "ang-mo-kio", "name": "Ang Mo Kio", "codes": ["NS16"]},
        {"kind": "exit", "station": "ang-mo-kio", "exit": "Exit A"},
    ]

    with (tmp_path / "failed_blocks.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert rows == [
        {
            "blk_no": "555",
            "street_full": "ANG MO KIO AVENUE 3",
            "reason": "missing_year",
            "found": "",
        },
        {"blk_no": "999", "street_full": "NOWHERE ROAD", "reason": "no_results", "found": "0"},
    ]

    meta = json.loads((tmp_path / "data" / "meta.json").read_text())
    assert meta == {"data_accessed": "2026-10-01"}

    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert (summary["kind"], summary["added"]) == ("refresh", 1)
    assert "Newly failing (2):" in summary["text"]


def test_a_failing_summary_only_warns(tmp_path, monkeypatch, caplog):
    def broken(*_):
        raise ValueError("boom")

    monkeypatch.setattr(run_module, "summarize", broken)
    monkeypatch.setattr(config, "APP_DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "FAILED_BLOCKS_PATH", tmp_path / "failed_blocks.csv")
    run_module.report_summary(run_module.Snapshot(), tmp_path / "summary.json")
    assert not (tmp_path / "summary.json").exists()
    assert "Could not write the run summary" in caplog.text


def test_no_summary_without_a_before_snapshot(tmp_path):
    run_module.report_summary(None, tmp_path / "summary.json")
    assert not (tmp_path / "summary.json").exists()


def test_write_failed_blocks_sorted(tmp_path):
    path = tmp_path / "f.csv"
    run_module.write_failed_blocks(
        [
            {"blk_no": "9", "street_full": "Z RD", "reason": "no_match", "found": 2},
            {"blk_no": "1", "street_full": "A RD", "reason": "no_results", "found": 0},
        ],
        path=path,
    )
    with path.open() as fh:
        rows = list(csv.DictReader(fh))
    assert [r["blk_no"] for r in rows] == ["1", "9"]


def _write_index(data_dir, n):
    data_dir.mkdir(parents=True, exist_ok=True)
    features = [{"type": "Feature", "properties": {"id": str(i)}} for i in range(n)]
    (data_dir / "index.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features})
    )


def test_check_block_count_allows_up_to_one_percent_drop(tmp_path):
    _write_index(tmp_path, 1000)
    run_module.check_block_count(990, tmp_path / "index.geojson")


def test_check_block_count_rejects_larger_drop(tmp_path):
    _write_index(tmp_path, 1000)
    with pytest.raises(RuntimeError, match="989 blocks"):
        run_module.check_block_count(989, tmp_path / "index.geojson")


def test_check_block_count_skips_when_no_index_yet(tmp_path):
    run_module.check_block_count(0, tmp_path / "index.geojson")


def _write_stations_file(data_dir, n_stations, n_exits=0):
    data_dir.mkdir(parents=True, exist_ok=True)
    features = [
        {"type": "Feature", "properties": {"kind": "station", "id": str(i), "codes": ["NS1"]}}
        for i in range(n_stations)
    ]
    features += [{"type": "Feature", "properties": {"kind": "exit", "station": "0"}}] * n_exits
    (data_dir / "stations.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features})
    )


def test_check_station_count_allows_one_station_in_a_hundred_to_go(tmp_path):
    _write_stations_file(tmp_path, 100)
    run_module.check_station_count(99, tmp_path / "stations.geojson")


def test_check_station_count_rejects_two_in_a_hundred(tmp_path):
    _write_stations_file(tmp_path, 100)
    with pytest.raises(RuntimeError, match="98 stations"):
        run_module.check_station_count(98, tmp_path / "stations.geojson")


def test_check_station_count_counts_only_the_station_features(tmp_path):
    _write_stations_file(tmp_path, 100, n_exits=300)
    run_module.check_station_count(99, tmp_path / "stations.geojson")
    with pytest.raises(RuntimeError, match="98 stations over the 100 live ones"):
        run_module.check_station_count(98, tmp_path / "stations.geojson")


def test_check_station_count_skips_when_no_stations_file_yet(tmp_path):
    run_module.check_station_count(0, tmp_path / "stations.geojson")


def _stub_stages(monkeypatch, tmp_path, n_records, n_skipped=0, n_stations=100):
    monkeypatch.setenv("ONEMAP_EMAIL", "e@x.com")
    monkeypatch.setenv("ONEMAP_PASSWORD", "pw")
    monkeypatch.setattr(config, "APP_DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "FAILED_BLOCKS_PATH", tmp_path / "failed_blocks.csv")
    monkeypatch.setattr(run_module, "get_token", lambda *a, **k: "tok")
    monkeypatch.setattr(
        run_module, "fetch_blocks", lambda *a, **k: [{"blk_no": "1", "street": "A RD"}] * 1000
    )
    sale = {"month": "2026-12", "id": "1-a-rd", "flat_type": "4room", "price": 5e5, "sqm": 90.0}
    monkeypatch.setattr(run_module, "fetch_sales", lambda *a: [sale] * 100)
    calls = []

    def geocode_all(session, token, blocks, **kw):
        calls.append("geocode")
        return blocks, []

    monkeypatch.setattr(run_module, "geocode_all", geocode_all)
    monkeypatch.setattr(run_module, "fetch_stations", lambda *a, **k: [{}] * n_stations)
    monkeypatch.setattr(run_module, "transform", lambda *a: ([{}] * n_records, [{}] * n_skipped))
    monkeypatch.setattr(run_module, "write_outputs", lambda *a, **k: calls.append("outputs"))
    monkeypatch.setattr(run_module, "write_stations", lambda *a, **k: calls.append("stations"))
    monkeypatch.setattr(run_module, "write_meta", lambda *a, **k: calls.append("meta"))
    monkeypatch.setattr(run_module, "write_failed_blocks", lambda *a, **k: calls.append("failures"))
    return calls


def test_run_writes_nothing_when_output_shrinks(tmp_path, monkeypatch):
    _write_index(tmp_path / "data", 1000)
    calls = _stub_stages(monkeypatch, tmp_path, n_records=500)

    with pytest.raises(RuntimeError, match="Refusing to write 500 blocks"):
        run_module.run()

    assert calls == ["geocode"]


def test_run_counts_skipped_blocks_against_the_guard(tmp_path, monkeypatch):
    _write_index(tmp_path / "data", 1000)
    calls = _stub_stages(monkeypatch, tmp_path, n_records=500, n_skipped=500)

    with pytest.raises(RuntimeError, match="Refusing to write 500 blocks"):
        run_module.run()

    assert calls == ["geocode"]


def test_run_writes_when_block_count_holds(tmp_path, monkeypatch):
    _write_index(tmp_path / "data", 1000)
    calls = _stub_stages(monkeypatch, tmp_path, n_records=995)

    run_module.run()

    assert calls == ["geocode", "outputs", "stations", "meta", "failures"]


def test_run_writes_nothing_when_the_stations_stage_fails(tmp_path, monkeypatch):
    calls = _stub_stages(monkeypatch, tmp_path, n_records=995)

    def no_codes(*_a, **_k):
        raise ValueError("stations with no code on an open line: NEW ONE")

    monkeypatch.setattr(run_module, "fetch_stations", no_codes)

    with pytest.raises(ValueError, match="NEW ONE"):
        run_module.run()

    assert calls == []


def test_run_passes_the_live_codes_to_the_stations_stage(tmp_path, monkeypatch):
    _write_stations_file(tmp_path / "data", 2)
    _stub_stages(monkeypatch, tmp_path, n_records=995)
    received = []

    def fetch_stations(_session, _token, live_codes):
        received.append(live_codes)
        return [{}] * 2

    monkeypatch.setattr(run_module, "fetch_stations", fetch_stations)

    run_module.run()

    assert received == [{"0": ["NS1"], "1": ["NS1"]}]


def test_station_guard_trips_before_geocoding(tmp_path, monkeypatch):
    _write_stations_file(tmp_path / "data", 100)
    calls = _stub_stages(monkeypatch, tmp_path, n_records=995, n_stations=50)

    with pytest.raises(RuntimeError, match="50 stations"):
        run_module.run()

    assert calls == []


def test_run_writes_nothing_when_the_resale_join_breaks(tmp_path, monkeypatch):
    calls = _stub_stages(monkeypatch, tmp_path, n_records=995)
    monkeypatch.setattr(run_module, "fetch_blocks", lambda *a: [{"blk_no": "2", "street": "A RD"}])

    with pytest.raises(RuntimeError, match="0 of 100 resale sales match"):
        run_module.run()

    assert calls == []


def test_resale_guard_trips_before_geocoding(tmp_path, monkeypatch):
    calls = _stub_stages(monkeypatch, tmp_path, n_records=995)
    monkeypatch.setattr(run_module, "load_live_sales_count", lambda *a: 200)

    with pytest.raises(RuntimeError, match="100 resale sales over the 200 live ones"):
        run_module.run()

    assert calls == []

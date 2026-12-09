import csv
from datetime import date

import pytest

from backend.app.survey_schema_v3 import (
    DAILY_HEADERS_V3, RAW_FIELDS_V3, classify_source, preprocess_core, read_daily_v3,
)


def example_raw():
    raw = dict.fromkeys(RAW_FIELDS_V3, "")
    raw.update(submitted_at="2026-11-01 21:00:00", respondent_id="TEST001",
               date="2026-11-01", morning_time="07:30", morning_sbp1="120",
               morning_dbp1="80", morning_context="Merokok, Berolahraga",
               evening_context="Tidak ada dari kegiatan di atas")
    return raw


def write_csv(path, headers, records):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(records)


def test_contract_exact_order_and_width(tmp_path):
    path = tmp_path / "daily.csv"
    raw = example_raw()
    write_csv(path, DAILY_HEADERS_V3, [[raw[k] for k in RAW_FIELDS_V3]])
    assert read_daily_v3(path) == [(2, raw)]
    headers = list(DAILY_HEADERS_V3)
    headers[16], headers[17] = headers[17], headers[16]
    write_csv(path, headers, [[raw[k] for k in RAW_FIELDS_V3]])
    with pytest.raises(ValueError, match="kolom 17"):
        read_daily_v3(path)
    write_csv(path, DAILY_HEADERS_V3[:-2], [[raw[k] for k in RAW_FIELDS_V3]])
    with pytest.raises(ValueError, match="30 kolom"):
        read_daily_v3(path)
    write_csv(path, DAILY_HEADERS_V3, [["x"] * 29])
    with pytest.raises(ValueError, match="Record 2"):
        read_daily_v3(path)
    write_csv(path, DAILY_HEADERS_V3, [])
    with pytest.raises(ValueError, match="tidak berisi"):
        read_daily_v3(path)


@pytest.mark.parametrize("day,expected", [
    (date(2026,10,27), "unclassified"), (date(2026,10,28), "actual"),
    (date(2026,12,2), "actual"), (date(2026,12,3), "simulation"),
    (date(2026,12,8), "simulation"), (date(2026,12,9), "unclassified"),
    (None, "unclassified"),
])
def test_source_boundaries(day, expected):
    assert classify_source(day) == expected


def test_core_normalizes_and_retains_missing():
    raw = example_raw()
    out, issues = preprocess_core(2, raw)
    assert out["respondent_id"] == "TEST001"
    assert out["date"] == date(2026,11,1)
    assert out["source_kind"] == "actual"
    assert out["morning_time"] == "07:30"
    assert out["morning_sbp1"] == 120
    assert out["morning_sbp2"] is None
    assert out["morning_context"] == "Merokok, Berolahraga"
    assert out["evening_context"] == "Tidak ada kegiatan di atas"
    assert issues == []


def test_invalid_field_not_guessed():
    raw = example_raw()
    raw.update(date="unknown", morning_sbp1="abc", morning_context="z")
    out, issues = preprocess_core(3, raw)
    assert out["source_kind"] == "unclassified"
    assert out["morning_sbp1"] is None
    assert out["morning_context"] is None
    assert {i["field"] for i in issues} == {"date", "morning_sbp1", "morning_context"}
    assert all(set(i) == {"source_row", "field", "code"} for i in issues)

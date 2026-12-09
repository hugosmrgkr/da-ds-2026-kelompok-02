import csv
import json
import hashlib

import pytest

from backend.app.caffeine_v3 import caffeine_total_ml, parse_packaged_ml, parse_servings
from backend.app.survey_schema_v3 import DAILY_HEADERS_V3, RAW_FIELDS_V3
from etl import preprocess_daily_v3 as cli


def raw_row(**kwargs):
    raw = dict.fromkeys(RAW_FIELDS_V3, "")
    raw.update(respondent_id="TEST001", date="2026-11-01", sleep_hours="7.5",
               light_minutes="20", moderate_minutes="30", heavy_minutes="0",
               coffee_servings="2", tea_servings="1", energy_servings="0", packaged_caffeine="Kopi 180, Teh 350")
    raw.update(kwargs)
    return raw


@pytest.mark.parametrize("raw,value", [("0",0),("5",5),("2 porsi",2),("1,0",1),("",None),("3 porsi atau lebih",None),("> 3 porsi",None),("-1",None),("1.5",None)])
def test_exact_servings(raw,value):
    assert parse_servings(raw)[0] == value


@pytest.mark.parametrize("raw,value", [("",0),("Kopi 180, Teh 350",530),("Teh 600, Energi 150",750),("Kopi 300 ml",300),("Kopi 180, ???",None),("NaN",None),("Energi -150",None),("Kopi 180,",None)])
def test_packaged(raw,value):
    assert parse_packaged_ml(raw)[0] == value


def test_combination_and_missing():
    assert caffeine_total_ml(2, raw_row()) == (1130, [])
    assert caffeine_total_ml(2, raw_row(coffee_servings="0", tea_servings="0", packaged_caffeine="")) == (0, [])
    result, issues = caffeine_total_ml(2, raw_row(energy_servings="1"))
    assert result is None and issues[0]["code"] == "energy_serving_ml_unconfirmed"
    assert caffeine_total_ml(2, raw_row(energy_servings="1"), 200) == (1330, [])
    assert caffeine_total_ml(2, raw_row(coffee_servings="", packaged_caffeine=""))[0] is None
    assert caffeine_total_ml(2, raw_row(packaged_caffeine="Kopi 180, invalid"))[0] is None
    with pytest.raises(ValueError):
        caffeine_total_ml(2, raw_row(), 0)


def test_output_split_and_guardrails(tmp_path, monkeypatch):
    private = tmp_path / "data/private/processed"
    monkeypatch.setattr(cli, "PRIVATE_PROCESSED", private)
    source = tmp_path / "raw.csv"
    rows = [raw_row(), raw_row(date="2026-12-03", energy_servings="1"), raw_row(date="2026-12-09")]
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(DAILY_HEADERS_V3)
        writer.writerows([[row[key] for key in RAW_FIELDS_V3] for row in rows])
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    target = private / "run"
    result = cli.run_preprocessing(source, target)
    assert result["source_counts"] == {"actual":1,"simulation":1,"unclassified":1}
    assert result["caffeine_missing_by_source"] == {"actual":0,"simulation":1,"unclassified":0}
    assert result["input_records"] == result["output_records"] == 3
    assert result["database_changed"] is False
    assert before == hashlib.sha256(source.read_bytes()).hexdigest()
    assert json.loads((target / "preprocessing_summary.json").read_text(encoding="utf-8")) == result
    for kind in cli.SOURCES:
        with (target / f"catatan_harian_{kind}_preprocessed.csv").open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            assert reader.fieldnames == list(cli.OUTPUT_FIELDS)
            saved = list(reader)
        assert len(saved) == 1 and saved[0]["source_kind"] == kind
        assert saved[0]["sleep_minutes"] == "450"
        assert saved[0]["caffeine_total_ml"] == ("" if kind == "simulation" else "1130")
        assert not {"coffee_servings", "tea_servings", "energy_servings", "packaged_caffeine", "sitting", "stress"} & saved[0].keys()
    with pytest.raises(ValueError, match="sudah ada"):
        cli.run_preprocessing(source,target)
    with pytest.raises(ValueError, match="Output wajib"):
        cli.run_preprocessing(source,tmp_path / "public")

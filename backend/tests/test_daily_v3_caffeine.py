import csv
import json
import hashlib

import pytest

from backend.app.caffeine_v3 import ENERGY_SERVING_ML, caffeine_total_ml, parse_packaged_ml, parse_servings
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
    assert ENERGY_SERVING_ML == 200
    assert caffeine_total_ml(2, raw_row(energy_servings="1")) == (1330, [])
    assert caffeine_total_ml(2, raw_row(energy_servings="2")) == (1530, [])
    result, issues = caffeine_total_ml(2, raw_row(energy_servings="1"), None)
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
    assert result["caffeine_missing_by_source"] == {"actual":0,"simulation":0,"unclassified":0}
    assert result["caffeine_conversion"]["energy_ml_per_sachet"] == 200
    assert result["caffeine_conversion"]["energy_conversion_basis"] == "team_standard_estimate_200_ml_per_sachet"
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
        assert saved[0]["caffeine_total_ml"] == ("1330" if kind == "simulation" else "1130")
        assert not {"coffee_servings", "tea_servings", "energy_servings", "packaged_caffeine", "sitting", "stress"} & saved[0].keys()
    with pytest.raises(ValueError, match="sudah ada"):
        cli.run_preprocessing(source,target)
    with pytest.raises(ValueError, match="Output wajib"):
        cli.run_preprocessing(source,tmp_path / "public")


def test_confirmed_actual_batch_preserves_provenance(tmp_path, monkeypatch):
    private = tmp_path / "data/private/processed"
    monkeypatch.setattr(cli, "PRIVATE_PROCESSED", private)
    source = tmp_path / "raw.csv"
    rows = [raw_row(), raw_row(date="2026-12-03", energy_servings="1", smoked="Tidak", smoke_count="2"),
            raw_row(date="2026-12-08"), raw_row(date="2026-12-09")]
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(DAILY_HEADERS_V3)
        writer.writerows([[row[key] for key in RAW_FIELDS_V3] for row in rows])
    before = source.read_bytes()
    target = private / "confirmed"
    summary = cli.run_preprocessing(source, target, confirm_all_actual=True)
    assert summary["source_counts"] == {"actual": 3, "simulation": 0, "unclassified": 1}
    assert summary["input_records"] == summary["output_records"] == 4
    assert summary["source_classification"]["historical_date_based_counts"] == {"actual": 1, "simulation": 2, "unclassified": 1}
    assert summary["source_classification"]["provenance_review_required"] is True
    assert summary["source_classification"]["reclassified_records"] == 2
    assert summary["source_periods"]["actual"] == ["2026-10-28", "2026-12-08"]
    assert source.read_bytes() == before
    with (target / "catatan_harian_actual_preprocessed.csv").open(encoding="utf-8-sig", newline="") as handle:
        actual = list(csv.DictReader(handle))
    assert len(actual) == 3 and all(r["source_kind"] == "actual" for r in actual)
    assert actual[1]["caffeine_total_ml"] == "1330"
    with (target / "preprocessing_issues.csv").open(encoding="utf-8-sig", newline="") as handle:
        issues = list(csv.DictReader(handle))
    assert any(i["code"] == "smoking_status_count_conflict" and i["source_kind"] == "actual" for i in issues)
    assert not any(i["code"] == "energy_serving_ml_unconfirmed" for i in issues)
    assert any(i["code"] == "source_period_unclassified" and i["source_kind"] == "unclassified" for i in issues)


def test_energy_standard_and_override():
    raw = raw_row(coffee_servings="1", tea_servings="2", energy_servings="3", packaged_caffeine="Energi 150")
    assert caffeine_total_ml(2, raw) == (1350, [])
    assert caffeine_total_ml(2, raw, 250) == (1500, [])
    assert cli.preprocess_row(2, raw)[0]["caffeine_total_ml"] == 1350
    assert caffeine_total_ml(2, raw_row(energy_servings=""))[0] is None
    assert caffeine_total_ml(2, raw_row(energy_servings="3 porsi atau lebih"))[0] is None
    assert caffeine_total_ml(2, raw_row(energy_servings="1", packaged_caffeine="NaN"))[0] is None

def test_cli_default_energy_standard(monkeypatch, tmp_path, capsys):
    import sys
    target = tmp_path / "data/private/processed/run"
    monkeypatch.setattr(cli, "PRIVATE_PROCESSED", target.parent)
    source = tmp_path / "raw.csv"
    row = raw_row(date="2026-12-03", energy_servings="1")
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(DAILY_HEADERS_V3)
        writer.writerow([row[key] for key in RAW_FIELDS_V3])
    monkeypatch.setattr(sys, "argv", ["preprocess_daily_v3", "--input", str(source), "--output-dir", str(target), "--confirm-all-actual"])
    cli.main()
    summary = json.loads((target / "preprocessing_summary.json").read_text(encoding="utf-8"))
    assert summary["source_counts"] == {"actual": 1, "simulation": 0, "unclassified": 0}
    assert summary["caffeine_conversion"]["energy_ml_per_sachet"] == 200
    assert summary["caffeine_missing_by_source"] == {"actual": 0, "simulation": 0, "unclassified": 0}
    assert "Output:" in capsys.readouterr().out

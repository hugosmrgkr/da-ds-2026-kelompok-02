import pytest

from backend.app.lifestyle_v3 import preprocess_lifestyle
from backend.app.survey_schema_v3 import RAW_FIELDS_V3


def raw_row(**updates):
    raw = dict.fromkeys(RAW_FIELDS_V3, "")
    raw.update(date="2026-12-03", respondent_id="TEST001", activity_type="Jalan kaki untuk olahraga",
               light_minutes="30", moderate_minutes="1 jam", heavy_minutes="20", sleep_hours="7,5 jam",
               salty_food="Ya", fruit="Tidak", vegetable="2 porsi", smoked="Tidak berlaku karena saya tidak merokok",
               smoke_count="0", medication="Tidak")
    raw.update(updates)
    return raw


def test_complete_lifestyle_same_contract_for_simulated_rows():
    out, issues = preprocess_lifestyle(2, raw_row())
    assert out["source_kind"] == "simulation"
    assert [out[n] for n in ("light_minutes", "moderate_minutes", "heavy_minutes", "activity_total_minutes")] == [30, 60, 20, 110]
    assert out["sleep_minutes"] == 450
    assert [out[n] for n in ("salty_food", "fruit", "vegetable", "smoked", "medication")] == ["Ya", "Tidak", "Ya", "Tidak", "Tidak"]
    assert out["smoke_count"] == 0
    assert not {"sitting", "stress", "sleep_hours"} & out.keys()
    assert not issues


@pytest.mark.parametrize("value,expected", [("7",420),("6,5",390),("450 menit",450),("7 jam 30 menit",450),("0",0),("",None),("06:30",None),("19",None)])
def test_sleep_conversion(value, expected, monkeypatch):
    monkeypatch.delenv("TOBA_SLEEP_EXPLICIT_UNITS", raising=False)
    monkeypatch.delenv("TOBA_SLEEP_BARE_NUMERIC_IS_HOURS", raising=False)
    assert preprocess_lifestyle(2, raw_row(sleep_hours=value))[0]["sleep_minutes"] == expected


def test_missing_and_invalid_activity_not_zero():
    out, issues = preprocess_lifestyle(2, raw_row(light_minutes="", moderate_minutes="-1", smoked="", fruit="", smoke_count=""))
    assert out["light_minutes"] is None
    assert out["moderate_minutes"] is None
    assert out["activity_total_minutes"] is None
    assert out["smoked"] is None and out["fruit"] is None and out["smoke_count"] is None
    assert any(i["field"] == "moderate_minutes" for i in issues)


def test_conflicts_retained_for_next_phase():
    out, issues = preprocess_lifestyle(2, raw_row(light_minutes="1000", moderate_minutes="500", smoked="Tidak", smoke_count="5"))
    assert out["activity_total_minutes"] is None
    assert out["light_minutes"] == 1000 and out["moderate_minutes"] == 500
    assert (out["smoked"], out["smoke_count"]) == ("Tidak", 5)
    assert {i["code"] for i in issues} == {"activity_total_exceeds_day", "smoking_status_count_conflict"}

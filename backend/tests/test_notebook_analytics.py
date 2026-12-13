"""Tests for the notebook's rules using generated data without respondent data."""

import json

import pandas as pd
import pytest

from backend.app.notebook_analytics import analytics_notebook
from backend.app.notebook_read import NotebookSnapshot


def _day(person, day, **fields):
    return {
        "respondent_id": person, "date": pd.Timestamp(day),
        "morning_sbp1": 120, "morning_sbp2": 116, "evening_sbp1": 130, "evening_sbp2": 134,
        "morning_dbp1": 70, "morning_dbp2": 74, "evening_dbp1": 76, "evening_dbp2": 80,
        "morning_context": "Minum kopi, teh, atau minuman berkafein", "evening_context": None,
        "sleep_minutes": 420, "light_minutes": 15, "moderate_minutes": 20, "heavy_minutes": 5,
        "activity_total_minutes": 40, "caffeine_total_ml": 200, "smoke_count": 0, "smoked": "Tidak",
        "medication": "Tidak", "salty_food": "Tidak", "fruit": "Ya", "vegetable": "Ya",
        "flag_smoking_conflict": False, "flag_timestamp_conflict": False, "flag_inconsistency": False,
        "flag_outlier": False, "flag_needs_review": False,
        **fields,
    }


def _snapshot(*days, medication_profiles=None):
    medication_profiles = medication_profiles or {}
    profiles = [{
        "respondent_id": name, "age": 26, "gender": None, "province": None, "city": None,
        "occupation": None, "education": None, "bp_medication_profile": medication_profiles.get(name, "Tidak"),
    } for name in sorted({d["respondent_id"] for d in days})]
    return NotebookSnapshot(True, "actual", profiles=pd.DataFrame(profiles), daily=pd.DataFrame(days))


def test_pairs_use_two_readings_and_equal_person_weights():
    src = _snapshot(
        _day("CP4-SYNTH-A", "2026-11-02"),
        _day("CP4-SYNTH-A", "2026-11-03", evening_sbp1=122, evening_sbp2=118),
        _day("CP4-SYNTH-B", "2026-11-02", evening_sbp1=118, evening_sbp2=118),
        _day("CP4-SYNTH-B", "2026-11-03", morning_sbp2=None),
    )
    result = analytics_notebook(src)
    comparison = result["session_comparison"][0]
    assert comparison["n_pasangan_hari"] == 3
    assert comparison["n_responden"] == 2
    assert comparison["mean_selisih_harian"] == pytest.approx(16 / 3)
    assert comparison["mean_selisih_bobot_setara_responden"] == pytest.approx(4)
    assert result["summary"]["n_catatan"] == 4
    assert result["summary"]["n_catatan_per_variabel"]["daily_sbp"] == 3
    assert result["quality"]["unavailable_variables"] == ["stress", "sitting"]
    assert result["respondent_summary"] is None
    assert "CP4-SYNTH" not in json.dumps(result, allow_nan=False)


def test_rolling_uses_consecutive_calendar_days_and_session_filter_keeps_pairs():
    days = [pd.Timestamp("2026-11-01") + pd.Timedelta(days=i) for i in (*range(7), 8)]
    src = _snapshot(*[_day("CP4-SYNTH", day) for day in days])
    result = analytics_notebook(src, {"session": "Pagi"})
    trend = result["daily_trend"]
    assert [row["daily_sbp_rolling7"] for row in trend] == [None] * 6 + [125, None]
    assert result["session_comparison"][0]["n_pasangan_hari"] == 8
    assert {row["sesi"] for row in result["lifestyle_associations"]["measurement_context"]} == {"Pagi"}
    assert not any(row["variabel"] == "evening_sbp_avg" for row in result["distributions"])


def test_smoking_uses_original_history_before_date_filter_and_masks_conflict():
    src = _snapshot(
        _day("CP4-SYNTH-A", "2026-11-01", smoked="Ya", smoke_count=3,
             flag_smoking_conflict=True, flag_inconsistency=True, flag_needs_review=True),
        _day("CP4-SYNTH-A", "2026-11-02"),
        _day("CP4-SYNTH-B", "2026-11-02"),
        _day("CP4-SYNTH-C", "2026-11-02", smoked="Ya", smoke_count=1),
    )
    all_days = analytics_notebook(src)
    assert all_days["summary"]["n_merokok_valid"] == 3
    assert all_days["quality"]["flags"]["flag_smoking_conflict"] == 1
    filtered = analytics_notebook(src, {"start_date": "2026-11-02"})
    groups = {row["kategori"]: row["n_catatan"] for row in filtered["lifestyle_associations"]["smoking"]}
    assert groups == {"Tidak perokok": 1, "Merokok hari ini": 1, "Tidak merokok hari ini": 1}


def test_sensitivity_preserves_main_data_and_medication_is_explicit_assumption():
    src = _snapshot(
        _day("CP4-SYNTH-A", "2026-11-01", flag_outlier=True, flag_needs_review=True),
        _day("CP4-SYNTH-B", "2026-11-02", medication="Ya"),
        medication_profiles={"CP4-SYNTH-A": "Ya"},
    )
    result = analytics_notebook(src, source_review_start="2026-11-02", medication_assumption=True)
    alternate = result["sensitivity"]["medication_assumption"]
    assert alternate["available"] and alternate["label"] == "ASUMSI - BUKAN DATA AKTUAL"
    assert result["lifestyle_associations"]["medication"][2]["n_catatan"] == 1
    assert alternate["rows"][2]["n_catatan"] == 0
    counts = {row["skenario"]: row["summary"]["n_catatan"] for row in result["sensitivity"]["scenarios"]}
    assert counts == {"utama_semua": 2, "sensitivitas_tanpa_outlier_iqr": 1,
                      "sensitivitas_tanpa_flag_review": 1, "sensitivitas_periode_sumber": 1}
    assert src.daily["medication"].tolist() == ["Tidak", "Ya"]


def test_caffeine_bins_and_medication_profile_fallback_preserve_denominators():
    src = _snapshot(
        *[_day("CP4-SYNTH", f"2026-11-0{i}", caffeine_total_ml=volume, fruit=None if i == 5 else "Ya")
          for i, volume in enumerate((0, 200, 400, 401, None), 1)]
    )
    src.profiles["bp_medication_profile"] = None
    result = analytics_notebook(src, medication_assumption=True)
    lifestyle = result["lifestyle_associations"]
    assert not result["scope"]["medication_profile_available"]
    assert not result["sensitivity"]["medication_assumption"]["available"]
    assert lifestyle["medication"][0]["kategori"] == "Tidak pernah melaporkan minum obat"
    assert {row["kategori"]: row["n_catatan"] for row in lifestyle["caffeine"]} == {
        "0": 1, ">0–200": 1, ">200–400": 1, ">400": 1,
    }
    fruit = next(row for row in lifestyle["diet"] if row["variabel"] == "fruit" and row["kategori"] == "Ya")
    assert fruit["n_catatan_valid"] == 4 and fruit["n_catatan"] == 4


def test_correlation_reports_pair_counts_and_not_available_when_filtered_empty():
    src = _snapshot(
        _day("CP4-SYNTH-A", "2026-11-01", sleep_minutes=400, morning_sbp1=101, morning_sbp2=101),
        _day("CP4-SYNTH-A", "2026-11-02", sleep_minutes=420, morning_sbp1=103, morning_sbp2=103),
        _day("CP4-SYNTH-B", "2026-11-02", sleep_minutes=440, morning_sbp1=105, morning_sbp2=105),
    )
    result = analytics_notebook(src, include_respondents=True)
    row = result["correlations"][0]
    assert (row["variabel"], row["outcome"]) == ("sleep_minutes", "morning_sbp_avg")
    assert row["n_catatan_pasangan"] == 3 and row["n_responden"] == 2
    assert row["n_responden_variasi_keduanya"] == 1
    assert row["pearson_pooled"] == pytest.approx(1)
    assert row["spearman_pooled"] == pytest.approx(1)
    assert row["pearson_dalam_responden"] == pytest.approx(1)
    assert row["pearson_antar_responden"] is None
    assert result["respondent_summary"]["rows"][0]["kode_responden_eda"] == "R01"
    assert "CP4-SYNTH" not in json.dumps(result, allow_nan=False)
    empty = analytics_notebook(src, {"start_date": "2026-12-01"}, include_respondents=True)
    assert not empty["summary"]["available"] and not empty["daily_trend"]
    assert empty["correlations"][0]["pearson_pooled"] is None
    assert not empty["respondent_summary"]["rows"]
    json.dumps(empty, allow_nan=False)


def test_review_flags_keep_denominators_and_distinguish_missing_measurements():
    src = _snapshot(
        _day("CP4-SYNTH-A", "2026-11-01", flag_outlier=True, flag_needs_review=True),
        _day("CP4-SYNTH-A", "2026-11-02", smoked="Tidak", smoke_count=2,
             flag_smoking_conflict=True, flag_inconsistency=True, flag_needs_review=True),
        _day("CP4-SYNTH-B", "2026-11-02", morning_sbp2=None),
    )
    result = analytics_notebook(src)
    quality = result["quality"]
    assert result["summary"]["n_catatan"] == quality["retained_rows"] == 3
    assert quality["review_rows"] == 2
    assert quality["total_bp_sessions"] == 6
    assert quality["complete_bp_sessions"] == 5
    assert quality["daily_target_complete"] == 2
    assert quality["missing_values"]["morning_sbp_avg"] == 1
    assert quality["missing_values"]["smoke_count_eda"] == 1
    assert quality["quality_status_counts"] == {
        "no_detected_issue": 1, "inconsistency": 1, "outlier": 1, "inconsistency_and_outlier": 0,
    }
    assert "stress" not in quality["missing_values"]
    assert result["summary"]["mean_morning_sbp_avg"] is not None


def test_authorized_summary_has_minimal_nullable_profile_without_source_ids():
    src = _snapshot(_day("CP4-SYNTH-A", "2026-11-01"), _day("CP4-SYNTH-A", "2026-11-03"))
    result = analytics_notebook(src, include_respondents=True)
    person = result["respondent_summary"]["rows"][0]
    assert person["kode_responden_eda"] == "R01"
    assert person["age"] == 26 and person["gender"] is None
    assert person["first_date"] == "2026-11-01" and person["last_date"] == "2026-11-03"
    assert not {"respondent_id", "conditions_json", "bp_medication_profile"} & person.keys()
    assert "CP4-SYNTH" not in json.dumps(result, allow_nan=False)


def test_source_period_policy_follows_exact_content_not_new_run_timestamp(monkeypatch):
    from backend.app import notebook_analytics as module
    identity = ("a" * 64, "b" * 64, "c" * 64)
    monkeypatch.setitem(module.REVIEW_DATASETS, identity, "2026-12-03")
    src = _snapshot(_day("CP4-SYNTH-A", "2026-12-02"), _day("CP4-SYNTH-A", "2026-12-03"))
    src.metadata = dict(zip(("data_version", "profile_sha256", "quality_sha256"), identity))
    src.metadata["run_id"] = "fixture_new_reproduction_run"
    result = analytics_notebook(src)
    assert result["sensitivity"]["source_review_start"] == "2026-12-03"
    scenario = next(row for row in result["sensitivity"]["scenarios"] if row["skenario"] == "sensitivitas_periode_sumber")
    assert scenario["summary"]["n_catatan"] == 1
    src.metadata["quality_sha256"] = "d" * 64
    unrelated = analytics_notebook(src)
    assert unrelated["sensitivity"]["source_review_start"] is None
    assert not any(row["skenario"] == "sensitivitas_periode_sumber" for row in unrelated["sensitivity"]["scenarios"])


def test_smoking_habit_is_based_on_valid_full_batch_and_stable_under_date_filter():
    days = []
    for i in range(4):
        date = f"2026-11-0{i+1}"
        days.extend([_day("A", date),
                     _day("B", date, smoked="Ya" if i == 0 else "Tidak", smoke_count=2 if i == 0 else 0),
                     _day("C", date, smoked="Ya" if i < 3 else "Tidak", smoke_count=8 if i < 3 else 0)])
    days[0].update(smoked="Ya", smoke_count=4, flag_smoking_conflict=True, flag_inconsistency=True, flag_needs_review=True)
    result = analytics_notebook(_snapshot(*days), {"start_date":"2026-11-04"})
    rows = result["lifestyle_associations"]["smoking_habit"]
    assert [r["n_responden"] for r in rows] == [1,1,1]
    assert [r["n_catatan"] for r in rows] == [1,1,1]
    full = analytics_notebook(_snapshot(*days))["lifestyle_associations"]
    assert [r["n_catatan"] for r in full["smoking_frequency_bands"]] == [1,0,3,0]
    assert [r["n_catatan"] for r in full["sleep_bands"]] == [0,0,12,0]

from dataclasses import replace
from datetime import date
import ast
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backend.app.feature_engineering import CATEGORICAL_FEATURES, FEATURES, TARGETS, as_wib, build_history
from backend.app.h7_registry import BASELINES, FORECAST, PAIRS, load_h7_release
from backend.app.notebook_read import NotebookSnapshot, read_notebook_snapshot
from backend.app.prediction_h7 import eligibility_h7, evaluation_h7, predict_h7
from backend.tests.test_h7_registry import release_folder
from backend.tests.test_notebook_etl import isolated_db
from etl.notebook_dataset import read_batch
from etl.notebook_warehouse import load_notebook_batch


@pytest.fixture
def snapshot_release(release_folder):
    folder, _, _, seal = release_folder
    release = load_h7_release(folder, trusted_root=folder, expected_manifest_sha256=seal())
    rows = []
    for i, day in enumerate(pd.date_range("2026-01-08", "2026-01-10")):
        rows.append({
            "respondent_id": "FIXTURE-A", "date": day, "submitted_at": day.tz_localize("Asia/Jakarta"),
            "morning_sbp1": 120 + i, "morning_sbp2": 121 + i, "morning_dbp1": 78, "morning_dbp2": 79,
            "evening_sbp1": 131, "evening_sbp2": 132, "evening_dbp1": 82, "evening_dbp2": 83,
            "flag_timestamp_conflict": False, "flag_smoking_conflict": i == 2, "smoke_count": i,
            "sleep_minutes": [400, None, 420][i], "light_minutes": 10, "moderate_minutes": 20,
            "heavy_minutes": 30, "caffeine_total_ml": 100.5, "salty_food": None, "fruit": "Ya",
            "vegetable": "Ya", "smoked": "Tidak",
        })
    snapshot = NotebookSnapshot(
        True, "actual", metadata={"run_id": release.source_run_id, **release.source_hashes},
        profiles=pd.DataFrame([{"respondent_id": name, "age": 23,
                                "profile_submitted_at": "2026-01-10T23:59:59+07:00"}
                               for name in ("FIXTURE-A", "FIXTURE-B")]),
        daily=pd.DataFrame(rows),
    )
    return snapshot, release


def test_forecast_builds_notebook_frame_and_returns_four_targets(snapshot_release, monkeypatch):
    snapshot, release = snapshot_release

    def predict(x):
        assert list(x.columns) == list(FEATURES)
        assert all(x[name].dtype == (object if name in CATEGORICAL_FEATURES else float) for name in FEATURES)
        row = x.iloc[0]
        assert row["morning_sbp_avg_D"] == 122.5
        assert row["morning_sbp_avg_mean3"] == 121.5
        assert row["sleep_minutes_mean3"] == 410 and row["caffeine_total_ml_D"] == 100.5
        assert row["smoke_count_eda_mean3"] == 0.5
        assert pd.isna(row["salty_food_D"]) and pd.isna(row["smoked_eda_D"])
        assert pd.isna(row["smoke_count_eda_D"]) and row["umur_profil"] == 23
        return [[119.5, 79.5, 131.25, 84.5]]

    monkeypatch.setattr(release.model, "predict", predict)
    result = predict_h7(snapshot, "FIXTURE-A", None, release)
    assert result["available"] and result["eligible"]
    assert result["cutoff"] == "2026-01-11T00:00:00+07:00" and result["target_date"] == "2026-01-17"
    assert list(result["prediction"]) == list(TARGETS)
    assert result["category"]["Pagi"]["label"] == "Optimal"
    assert [row["date"] for row in result["history_daily"]] == ["2026-01-08", "2026-01-09", "2026-01-10"]
    assert result["last_observed"] == result["history_daily"][-1]
    assert result["last_observed"]["morning_sbp_avg"] == 122.5
    assert result["predicted_change_from_origin"]["morning_sbp_avg"] == -3.0
    assert result["actual_at_target"] is None and result["actual_error"] is None
    assert result["prediction_semantics"] == "point_forecast_at_D_plus_7"
    json.dumps(result, allow_nan=False)


def test_features_match_the_unchanged_final_notebook_on_synthetic_history(snapshot_release):
    """Parity against notebook functions, without running training or private cells."""
    snapshot, release = snapshot_release
    notebook_path = Path(__file__).resolve().parents[2] / "notebooks/data_modeling_toba_health_insight_final.ipynb"
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    namespace = {"pd": pd, "np": np}
    for cell in notebook["cells"]:
        if cell["cell_type"] != "code":
            continue
        source = "".join(cell["source"])
        tree = ast.parse(source)
        if source.startswith("HORIZON = 7"):
            body = [node for node in tree.body if isinstance(node, ast.Assign)]
        else:
            body = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name in {"bentuk_riwayat", "X_of"}]
        if body:
            exec(compile(ast.Module(body=body, type_ignores=[]), str(notebook_path), "exec"), namespace)

    work = snapshot.daily.copy()
    for target in TARGETS:
        stem = target.removesuffix("_avg")
        work[target] = (work[f"{stem}1"] + work[f"{stem}2"]) / 2
    work["smoked_eda"] = work["smoked"].mask(work["flag_smoking_conflict"])
    work["smoke_count_eda"] = work["smoke_count"].mask(work["flag_smoking_conflict"])
    work["submitted_at_ml"] = work["submitted_at"].dt.tz_localize(None)
    work["ml_target_valid"] = ~work["flag_timestamp_conflict"]
    work["umur_profil"] = 23.0
    work["profil_dikirim"] = pd.Timestamp("2026-01-10T23:59:59")
    notebook_history = namespace["bentuk_riwayat"](work)
    expected = namespace["X_of"](notebook_history)
    actual = build_history(snapshot, "FIXTURE-A", date(2026, 1, 10), release.cutoff).features
    pd.testing.assert_frame_equal(actual.reset_index(drop=True), expected.reset_index(drop=True))


@pytest.mark.parametrize("change", ["inverted", "zero", "negative", "infinite"])
def test_logically_invalid_history_is_not_used_for_a_forecast(snapshot_release, change):
    snapshot, release = snapshot_release
    if change == "inverted":
        snapshot.daily.loc[1, ["morning_sbp1", "morning_sbp2"]] = 60
    elif change == "zero":
        snapshot.daily.loc[1, ["morning_dbp1", "morning_dbp2"]] = 0
    elif change == "negative":
        snapshot.daily.loc[1, ["evening_sbp1", "evening_sbp2"]] = -1
    else:
        snapshot.daily["morning_sbp2"] = snapshot.daily["morning_sbp2"].astype(float)
        snapshot.daily.loc[1, "morning_sbp2"] = np.inf
    result = predict_h7(snapshot, "FIXTURE-A", "2026-01-10", release)
    assert not result["available"] and not result["eligible"]
    assert result["reason_codes"] == ["INVALID_HISTORY_BP"] and result["prediction"] is None


def test_observed_target_is_separate_and_never_used_to_build_features(snapshot_release, monkeypatch):
    snapshot, release = snapshot_release
    future = snapshot.daily.iloc[-1].copy()
    future["date"] = pd.Timestamp("2026-01-17")
    future["submitted_at"] = pd.Timestamp("2026-01-17T22:00:00+07:00")
    future["morning_sbp1"], future["morning_sbp2"] = 150, 152
    snapshot.daily = pd.concat([snapshot.daily, pd.DataFrame([future])], ignore_index=True)

    def predict(x):
        assert x["morning_sbp_avg_D"].iat[0] == 122.5
        assert x["morning_sbp_avg_mean3"].iat[0] == 121.5
        return [[125.0, 80.0, 132.0, 83.0]]

    monkeypatch.setattr(release.model, "predict", predict)
    result = predict_h7(snapshot, "FIXTURE-A", "2026-01-10", release)
    assert result["actual_at_target"]["morning_sbp_avg"] == 151.0
    assert result["actual_error"]["morning_sbp_avg"] == -26.0
    assert result["predicted_change_from_origin"]["morning_sbp_avg"] == 2.5
    assert result["actual_at_target_status"] == "observed"
    assert len(result["history_daily"]) == 3

    snapshot.daily.loc[3, "flag_timestamp_conflict"] = True
    result = predict_h7(snapshot, "FIXTURE-A", "2026-01-10", release)
    assert result["available"] and result["actual_at_target"] is None and result["actual_error"] is None
    assert result["actual_at_target_status"] == "invalid_or_unavailable"


@pytest.mark.parametrize("change, reason", [
    ("gap", "HISTORY_GAP"), ("missing_reading", "INVALID_HISTORY_BP"), ("conflict", "TIMESTAMP_CONFLICT"),
    ("late", "LATE_SUBMISSION"), ("before", "ORIGIN_BEFORE_MODEL_CUTOFF"), ("after", "ORIGIN_NOT_VERIFIED"),
    ("invalid", "INVALID_INPUT"), ("unknown", "UNKNOWN_RESPONDENT"), ("unfitted", "UNKNOWN_TO_MODEL"),
    ("hash", "BATCH_MISMATCH"), ("batch", "BATCH_MISMATCH"), ("missing_model", "MODEL_UNAVAILABLE"),
    ("synthetic", "SOURCE_NOT_ACTUAL"),
])
def test_ineligible_requests_return_no_prediction(snapshot_release, change, reason):
    snapshot, release = snapshot_release
    respondent, origin = "FIXTURE-A", "2026-01-10"
    if change == "gap":
        snapshot.daily = snapshot.daily.drop(index=1)
    elif change == "missing_reading":
        snapshot.daily.loc[1, "morning_sbp2"] = np.nan
    elif change == "conflict":
        snapshot.daily.loc[1, "flag_timestamp_conflict"] = True
    elif change == "late":
        snapshot.daily.loc[1, "submitted_at"] = release.cutoff
    elif change in {"before", "after", "invalid"}:
        origin = {"before": date(2026, 1, 9), "after": "2026-01-11", "invalid": "2026-01-10T00:00:00"}[change]
    elif change in {"unknown", "unfitted"}:
        respondent = "FIXTURE-UNKNOWN" if change == "unknown" else "FIXTURE-B"
    elif change in {"hash", "batch"}:
        snapshot.metadata["quality_sha256" if change == "hash" else "run_id"] = "other"
    elif change == "missing_model":
        release = None
    else:
        snapshot.source_kind = "synthetic"
    eligibility = eligibility_h7(snapshot, respondent, origin, release)
    result = predict_h7(snapshot, respondent, origin, release)
    assert not eligibility["eligible"] and not result["available"]
    assert result["prediction"] is None and result["reason_codes"] == [reason]


def test_profile_at_cutoff_is_hidden_and_baseline_uses_two_complete_readings(snapshot_release):
    snapshot, release = snapshot_release
    snapshot.profiles.loc[0, "profile_submitted_at"] = release.cutoff.isoformat()
    baseline = replace(release, model=None, chosen_name="Mean3", baseline_columns=BASELINES["Mean3"])
    result = predict_h7(snapshot, "FIXTURE-A", "2026-01-10", baseline)
    assert result["prediction"]["morning_sbp_avg"] == 121.5
    assert result["category"]["Pagi"]["label"] == "Umur belum tersedia"


@pytest.mark.parametrize("output", [[[120, 80]], [[np.nan, 80, 120, 80]], [[70, 80, 120, 80]], [[120, 0, 120, 80]]])
def test_unusable_model_output_is_rejected(snapshot_release, monkeypatch, output):
    snapshot, release = snapshot_release
    monkeypatch.setattr(release.model, "predict", lambda _: output)
    result = predict_h7(snapshot, "FIXTURE-A", None, release)
    assert not result["available"] and result["eligible"] and result["prediction"] is None
    assert result["reason_codes"] == ["INVALID_MODEL_OUTPUT"]


def test_evaluation_keeps_aggregate_scopes_and_is_unavailable_for_other_batches(snapshot_release):
    snapshot, release = snapshot_release
    report = evaluation_h7(snapshot, release)
    encoded = json.dumps(report, allow_nan=False)
    assert report["available"] and "Mean3" in encoded and "FIXTURE-A" not in encoded
    assert {row["split"] for row in report["validation_ranking"]} == {"validation"}
    assert {row["split"] for row in report["test_summary"]} == {"testing"}
    snapshot.metadata["profile_sha256"] = "other"
    assert evaluation_h7(snapshot, release)["reason_codes"] == ["BATCH_MISMATCH"]
    assert evaluation_h7(snapshot, release)["validation_ranking"] == []


@pytest.mark.skipif(os.getenv("H7_PRIVATE_PARITY") != "1", reason="Private H+7 comparison is opt-in")
def test_private_forecast_parity_against_final_export(isolated_db):
    """Only aggregate pass/fail leaves this disposable PostgreSQL test."""
    run = Path(os.environ["H7_PRIVATE_RUN_DIR"])
    expected_hash = os.environ["H7_PRIVATE_MANIFEST_SHA256"]
    release = load_h7_release(run, trusted_root=os.environ["H7_PRIVATE_TRUSTED_ROOT"],
                              expected_manifest_sha256=expected_hash)
    csv = pd.read_csv(run / FORECAST, dtype={"respondent_id": str})
    with isolated_db.begin():
        load_notebook_batch(isolated_db, read_batch(os.environ["H7_PRIVATE_BATCH_DIR"]))
        snapshot = read_notebook_snapshot(isolated_db)
    metadata = json.loads((run / "status_modeling.json").read_bytes())
    if (not snapshot.available or len(snapshot.daily) != metadata["rows_core"]
            or len(snapshot.profiles) != metadata["forecast_total"]):
        pytest.fail("Isolated snapshot did not match the verified notebook run", pytrace=False)
    report = evaluation_h7(snapshot, release)
    if not report["available"] or len(report["validation_ranking"]) != metadata["validation_candidates"]:
        pytest.fail("Aggregate report did not match the verified notebook run", pytrace=False)
    json.dumps(report, allow_nan=False)
    _check_private_features(snapshot, run)
    predictions = {}
    for respondent in snapshot.profiles["respondent_id"]:
        prediction = predict_h7(snapshot, respondent, None, release)
        if prediction["available"]:
            predictions[respondent] = prediction
    expected = csv.set_index("respondent_id")
    if set(predictions) != set(expected.index) or len(predictions) != metadata["forecast_eligible"]:
        pytest.fail("Eligible respondent set differs from the notebook export", pytrace=False)
    for respondent, result in predictions.items():
        row = expected.loc[respondent]
        if result["origin_date"] != row["origin_date"] or result["target_date"] != row["target_date"]:
            pytest.fail("Forecast dates differ from the notebook export", pytrace=False)
        try:
            np.testing.assert_allclose(list(result["prediction"].values()),
                                       [row[f"pilihan_{name}"] for name in TARGETS], rtol=1e-10, atol=1e-10)
        except AssertionError:
            pytest.fail("Forecast targets differ from the notebook export", pytrace=False)
        for session in ("Pagi", "Malam"):
            prefix = f"pilihan_{session.lower()}"
            category = result["category"][session]
            if (category["label"] != row[f"{prefix}_kategori"]
                    or category["isolated_systolic"] != row[f"{prefix}_sistolik_terisolasi"]
                    or category["low_value"] != row[f"{prefix}_penanda_nilai_rendah"]):
                pytest.fail("Reference categories differ from the notebook export", pytrace=False)


def _check_private_features(snapshot, run):
    """Compare every input column on sampled historical pairs spanning the cohort."""
    pairs = pd.read_csv(run / PAIRS, dtype={"respondent_id": str}, keep_default_na=False,
                        na_values=[""])
    # First and last exported pair per respondent cover early and late cutoffs.
    groups = pairs.groupby("respondent_id", sort=False)
    sampled = pairs.loc[groups.head(1).index.union(groups.tail(1).index)]
    numeric = [name for name in FEATURES if name not in CATEGORICAL_FEATURES]
    for _, row in sampled.iterrows():
        history = build_history(snapshot, row["respondent_id"], date.fromisoformat(row["origin_date"]),
                                as_wib(row["cutoff"]))
        if history.reason:
            pytest.fail("Exported feature window was rejected", pytrace=False)
        actual = history.features.iloc[0]
        try:
            np.testing.assert_allclose(actual[numeric].to_numpy(dtype=float),
                                       row[numeric].to_numpy(dtype=float), rtol=1e-10, atol=1e-10)
        except AssertionError:
            pytest.fail("Numeric features differ from the notebook export", pytrace=False)
        for name in CATEGORICAL_FEATURES:
            expected, value = row[name], actual[name]
            if pd.isna(expected) and pd.isna(value):
                continue
            if pd.isna(expected) or pd.isna(value) or expected != value:
                pytest.fail("Categorical features differ from the notebook export", pytrace=False)

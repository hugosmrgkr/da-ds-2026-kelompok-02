"""Internal H+7 service. The caller controls authorization and HTTP projection."""

from copy import deepcopy
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .bp_reference import bp_reference
from .feature_engineering import HISTORY, HORIZON, TARGETS, History, as_wib, build_history, resolve_origin
from .h7_registry import H7Release
from .notebook_read import NotebookSnapshot

CONTRACT_VERSION = "cp4-h7-v1"
REFERENCE_NOTE = "Prediksi satu titik pada D+7 untuk penelitian. Bukan diagnosis medis."
LIMITATIONS = (
    "Testing retrospektif dengan sampel kecil dan pengamatan berulang.",
    "Pemilihan metode memakai validation. Forecast operasional memakai cutoff fit tersendiri.",
    "Macro MAE, RMSE, dan R² merata-ratakan metrik tiap target. R² mengukur koefisien determinasi.",
    "Kategori mengacu pada tabel referensi penelitian untuk orang dewasa.",
)


def _release_reason(snapshot: NotebookSnapshot, release: H7Release | None) -> str | None:
    if not snapshot.available or snapshot.source_kind != "actual":
        return snapshot.reason_code or "SOURCE_NOT_ACTUAL"
    if release is None:
        return "MODEL_UNAVAILABLE"
    if snapshot.metadata.get("run_id") != release.source_run_id or any(
        snapshot.metadata.get(name) != value for name, value in release.source_hashes.items()
    ):
        return "BATCH_MISMATCH"
    return None


def _eligibility(snapshot: NotebookSnapshot, respondent_id: str, origin_date: date | str | None,
                 release: H7Release | None) -> History:
    reason = _release_reason(snapshot, release)
    if reason:
        return History(reason=reason)
    if not isinstance(respondent_id, str) or not respondent_id.strip():
        return History(reason="INVALID_INPUT")
    try:
        origin = resolve_origin(origin_date, snapshot.daily)
        cutoff = as_wib(origin + timedelta(days=1))
        origin + timedelta(days=HORIZON)
    except KeyError:
        return History(reason="INVALID_SNAPSHOT")
    except (TypeError, ValueError, OverflowError):
        return History(reason="INVALID_INPUT")
    if cutoff < release.cutoff:
        return History(origin, cutoff, "ORIGIN_BEFORE_MODEL_CUTOFF")
    if cutoff != release.cutoff:
        return History(origin, cutoff, "ORIGIN_NOT_VERIFIED")
    try:
        if not snapshot.profiles["respondent_id"].eq(respondent_id).any():
            return History(origin, cutoff, "UNKNOWN_RESPONDENT")
        if respondent_id not in release.known_ids:
            return History(origin, cutoff, "UNKNOWN_TO_MODEL")
        return build_history(snapshot, respondent_id, origin, cutoff)
    except (KeyError, TypeError, ValueError, OverflowError):
        return History(origin, cutoff, "INVALID_SNAPSHOT")


def _status(snapshot: NotebookSnapshot, history: History, release: H7Release | None) -> dict:
    return {
        "contract_version": CONTRACT_VERSION,
        "source_kind": snapshot.source_kind,
        "available": history.reason is None,
        "eligible": history.reason is None,
        "origin_date": history.origin.isoformat() if history.origin else None,
        "cutoff": history.cutoff.isoformat() if history.cutoff is not None else None,
        "target_date": (history.origin + timedelta(days=HORIZON)).isoformat() if history.origin else None,
        "history_days": HISTORY, "horizon_days": HORIZON, "unit": "mmHg",
        "model_run_id": release.run_id if release else None,
        "source_run_id": snapshot.metadata.get("run_id"),
        "data_version": snapshot.metadata.get("data_version"),
        "reason_codes": [history.reason] if history.reason else [],
    }


def eligibility_h7(snapshot: NotebookSnapshot, respondent_id: str, origin_date: date | str | None,
                   release: H7Release | None) -> dict:
    return _status(snapshot, _eligibility(snapshot, respondent_id, origin_date, release), release)


def prediction_eligibility_h7(snapshot: NotebookSnapshot, release: H7Release | None) -> dict | None:
    """Authorized selection metadata; never run model.predict or expose readings.

    The HTTP caller must authorize actual respondent access before returning the
    eligible IDs. Counts use the same origin and rules as the prediction route.
    """
    if _release_reason(snapshot, release):
        return None
    ids = sorted(snapshot.profiles["respondent_id"].dropna().unique())
    result = {"origin_date": None, "cutoff": None, "target_date": None,
              "eligible_ids": [], "eligible_count": 0,
              "total_respondents": len(ids), "reason_counts": {}, "respondent_checks": []}
    for respondent_id in ids:
        status = eligibility_h7(snapshot, respondent_id, None, release)
        for field in ("origin_date", "cutoff", "target_date"):
            if status.get(field) is not None:
                result[field] = status[field]
        # Explicit per-respondent audit, only returned by the authorized metadata route.
        # Do not mutate the quality flags or bypass the original model contract.
        issues = []
        if status["origin_date"]:
            origin = pd.Timestamp(status["origin_date"])
            cutoff = as_wib(status["cutoff"])
            selected = snapshot.daily.loc[snapshot.daily["respondent_id"].eq(respondent_id)]
            for day in pd.date_range(origin - timedelta(days=HISTORY-1), origin):
                rows = selected.loc[selected["date"].eq(day)]
                entry = {"date": day.date().isoformat(), "reason_codes": []}
                if len(rows) != 1:
                    entry["reason_codes"].append("HISTORY_GAP")
                else:
                    row = rows.iloc[0]
                    if not row["flag_timestamp_conflict"] == False:
                        entry["reason_codes"].append("TIMESTAMP_CONFLICT")
                        entry["submitted_at"] = as_wib(row["submitted_at"]).isoformat()
                        for field in ("morning_time", "evening_time"):
                            if field in row and pd.notna(row[field]):
                                entry[field] = str(row[field])
                    if as_wib(row["submitted_at"]) >= cutoff:
                        entry["reason_codes"].append("LATE_SUBMISSION")
                if entry["reason_codes"]:
                    issues.append(entry)
        result["respondent_checks"].append({"respondent_id": respondent_id,
            "eligible": status["eligible"], "reason_codes": status["reason_codes"], "history_issues": issues})
        if status["eligible"]:
            result["eligible_ids"].append(respondent_id)
        else:
            for reason in set(status.get("reason_codes") or ["INVALID_SNAPSHOT"]):
                result["reason_counts"][reason] = result["reason_counts"].get(reason, 0) + 1
    result["eligible_count"] = len(result["eligible_ids"])
    result["reason_counts"] = dict(sorted(result["reason_counts"].items()))
    return result


def _observed_values(row: pd.Series) -> dict | None:
    """Use both original readings; a partial session is never a complete target."""
    values = {}
    for target in TARGETS:
        stem = target.removesuffix("_avg")
        pair = pd.to_numeric(pd.Series([row[f"{stem}1"], row[f"{stem}2"]]), errors="coerce")
        if not np.isfinite(pair.to_numpy(dtype=float)).all():
            return None
        values[target] = float(pair.mean())
    output = tuple(values.values())
    if not (all(value > 0 for value in output) and output[0] > output[1] and output[2] > output[3]):
        return None
    return {"date": pd.Timestamp(row["date"]).date().isoformat(), **values}


def _observation_context(snapshot: NotebookSnapshot, respondent_id: str, history: History) -> dict:
    """Minimal authorized chart projection; never feeds future observations into X."""
    days = snapshot.daily.loc[snapshot.daily["respondent_id"].eq(respondent_id)]
    dates = pd.date_range(history.origin - timedelta(days=HISTORY - 1), history.origin)
    observed = days.loc[days["date"].isin(dates)].sort_values("date")
    history_daily = [_observed_values(row) for _, row in observed.iterrows()]
    target = days.loc[days["date"].eq(pd.Timestamp(history.origin + timedelta(days=HORIZON)))]
    actual = None
    status = "not_observed" if target.empty else "invalid_or_unavailable"
    if len(target) == 1:
        row = target.iloc[0]
        try:
            valid_time = row["flag_timestamp_conflict"] == False and as_wib(row["submitted_at"]) >= history.cutoff
            actual = _observed_values(row) if valid_time else None
        except (KeyError, TypeError, ValueError, OverflowError):
            actual = None
        if actual is not None:
            status = "observed"
    return {"history_daily": history_daily, "last_observed": history_daily[-1],
            "actual_at_target": actual, "actual_at_target_status": status}


def predict_h7(snapshot: NotebookSnapshot, respondent_id: str, origin_date: date | str | None,
               release: H7Release | None) -> dict:
    history = _eligibility(snapshot, respondent_id, origin_date, release)
    result = {**_status(snapshot, history, release), "prediction": None, "category": None}
    if history.reason:
        return result
    x = history.features
    try:
        predicted = release.model.predict(x) if release.model is not None else x[list(release.baseline_columns)]
        output = np.asarray(predicted, dtype=float)
    except Exception:
        return {**result, "available": False, "reason_codes": ["MODEL_PREDICTION_FAILED"]}
    if (output.shape != (1, len(TARGETS)) or not np.isfinite(output).all() or not (output > 0).all()
            or output[0, 0] <= output[0, 1] or output[0, 2] <= output[0, 3]):
        return {**result, "available": False, "reason_codes": ["INVALID_MODEL_OUTPUT"]}
    values = tuple(map(float, output[0]))
    age = float(x["umur_profil"].iat[0])
    context = _observation_context(snapshot, respondent_id, history)
    prediction = dict(zip(TARGETS, values))
    actual = context["actual_at_target"]
    return {**result, **context, "respondent_id": respondent_id, "prediction": prediction,
            "predicted_change_from_origin": {key: value - context["last_observed"][key]
                                             for key, value in prediction.items()},
            "actual_error": {key: value - actual[key] for key, value in prediction.items()} if actual else None,
            "prediction_semantics": "point_forecast_at_D_plus_7",
            "category": {"Pagi": bp_reference(*values[:2], age), "Malam": bp_reference(*values[2:], age)},
            "model_name": release.chosen_name, "message": REFERENCE_NOTE}


def evaluation_h7(snapshot: NotebookSnapshot, release: H7Release | None) -> dict:
    reason = _release_reason(snapshot, release)
    result = {
        "contract_version": CONTRACT_VERSION, "available": reason is None,
        "run_id": None, "source_run_id": None, "forecast_cutoff": None, "unit": "mmHg",
        "validation_ranking": [], "validation_groups": [], "test_summary": [], "test_per_target": [],
        "coverage": {"split": [], "split_coverage": [], "forecast_coverage": []},
        "category_summary": [], "category_confusion": [], "limitations": list(LIMITATIONS),
        "reason_codes": [reason] if reason else [],
        "metric_definition": {
            "mae": "Rata-rata selisih absolut prediksi dan observasi (mmHg).",
            "rmse": "Akar rata-rata kuadrat selisih prediksi dan observasi (mmHg).",
            "macro": "Rata-rata sederhana metrik empat target; bukan metrik yang dihitung ulang dari filter dashboard.",
            "r2": "Koefisien determinasi; bukan persentase akurasi klinis.",
        },
    }
    if reason:
        return result
    tables = deepcopy(release.tables)
    coverage = {key: tables.pop(key) for key in result["coverage"]}
    return {**result, **tables, "coverage": coverage, "run_id": release.run_id,
            "source_run_id": release.source_run_id, "forecast_cutoff": release.cutoff.isoformat(),
            "best_ml_validation": release.model_name, "best_overall_validation": release.chosen_name}

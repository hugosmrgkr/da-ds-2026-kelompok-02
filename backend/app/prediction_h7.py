"""Internal H+7 service. The caller controls authorization and HTTP projection."""

from copy import deepcopy
from datetime import date, timedelta

import numpy as np

from .bp_reference import bp_reference
from .feature_engineering import HISTORY, HORIZON, TARGETS, History, as_wib, build_history, resolve_origin
from .h7_registry import H7Release
from .notebook_read import NotebookSnapshot

CONTRACT_VERSION = "cp4-h7-v1"
REFERENCE_NOTE = "Kategori referensi penelitian. Gunakan untuk konteks akademik."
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
    return {**result, "respondent_id": respondent_id, "prediction": dict(zip(TARGETS, values)),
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
    }
    if reason:
        return result
    tables = deepcopy(release.tables)
    coverage = {key: tables.pop(key) for key in result["coverage"]}
    return {**result, **tables, "coverage": coverage, "run_id": release.run_id,
            "source_run_id": release.source_run_id, "forecast_cutoff": release.cutoff.isoformat(),
            "best_ml_validation": release.model_name, "best_overall_validation": release.chosen_name}

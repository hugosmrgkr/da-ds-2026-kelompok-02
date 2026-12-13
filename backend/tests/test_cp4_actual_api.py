
"""Pengujian integrasi HTTP CP4 menggunakan fixture sintetis."""

from io import BytesIO

import pandas as pd
import pytest

from sqlalchemy.orm import Session

from app import main, security
from app.models import SourceState
from app.notebook_read import NotebookSnapshot

from test_cp3_stage1 import client

from backend.tests.test_h7_registry import release_folder
from backend.tests.test_prediction_h7 import snapshot_release


ADMIN = "cp4-test-admin"
VIEWER = "cp4-test-viewer"


def auth(token=ADMIN):
    return {"Authorization": f"Bearer {token}"}


# ============================================================
# FIXTURE INTEGRASI CP4
# ============================================================

@pytest.fixture
def cp4_api(
    client,
    warehouse_engine,
    snapshot_release,
    monkeypatch
):
    security.reset_state()

    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("ALLOW_ACTUAL_DATA_VIEW", "true")

    monkeypatch.setenv(
        "ADMIN_TOKEN_SHA256",
        security.sha256_hex(ADMIN)
    )

    monkeypatch.setenv(
        "VIEWER_TOKEN_SHA256",
        security.sha256_hex(VIEWER)
    )

    snapshot, release = snapshot_release

    # Melengkapi fixture model dengan kolom analitik.
    snapshot.profiles = snapshot.profiles.assign(
        gender="Laki-laki",
        province="Provinsi Fixture",
        city="Kota Fixture",
        occupation="Mahasiswa",
        education="SMA",
        bp_medication_profile="Tidak"
    )

    snapshot.daily = snapshot.daily.assign(
        activity_total_minutes=60,
        medication="Tidak",
        morning_context=None,
        evening_context=None,
        flag_inconsistency=False,
        flag_outlier=False,
        flag_needs_review=False,
        quality_status="no_detected_issue"
    )

    snapshot.daily.loc[
        snapshot.daily["flag_smoking_conflict"],
        [
            "flag_inconsistency",
            "flag_needs_review"
        ]
    ] = True

    snapshot.daily.loc[
        snapshot.daily["flag_smoking_conflict"],
        "quality_status"
    ] = "inconsistency"

    sessions = []

    for row in snapshot.daily.to_dict("records"):
        for label, prefix in (
            ("Pagi", "morning"),
            ("Malam", "evening")
        ):
            sessions.append({
                "respondent_id": row["respondent_id"],
                "date": row["date"],
                "session": label,
                "sbp1": row[f"{prefix}_sbp1"],
                "sbp2": row[f"{prefix}_sbp2"],
                "dbp1": row[f"{prefix}_dbp1"],
                "dbp2": row[f"{prefix}_dbp2"]
            })

    snapshot.sessions = pd.DataFrame(sessions)

    snapshot.metadata[
        "source_verified_independently"
    ] = False

    snapshot.metadata["private_marker"] = (
        "PRIVATE-FIXTURE-MARKER"
    )

    # Identitas sumber hanya pada database pengujian.
    with Session(warehouse_engine) as db:
        db.add(
            SourceState(
                id=1,
                source_name="CP4 test fixture",
                source_kind="actual",
                row_count=len(snapshot.daily),
                quality_json="{}"
            )
        )

        db.commit()

    monkeypatch.setattr(
        main,
        "read_notebook_snapshot",
        lambda db: snapshot
    )

    monkeypatch.setattr(
        main.app.state,
        "h7_release",
        release
    )

    # Keluaran deterministik khusus pengujian adapter HTTP.
    monkeypatch.setattr(
        main,
        "configured_release",
        lambda request: release
    )

    yield client, snapshot, release

    security.reset_state()


# ============================================================
# AUTENTIKASI DAN OTORISASI
# ============================================================

@pytest.mark.parametrize(
    "token,status",
    [
        (None, 401),
        ("wrong-token", 401),
        (VIEWER, 403)
    ]
)
def test_actual_access_rejected_before_snapshot(
    cp4_api, monkeypatch, token, status
):
    api, _, _ = cp4_api

    def forbidden(*args, **kwargs):
        pytest.fail(
            "Snapshot dibaca sebelum otorisasi."
        )

    monkeypatch.setattr(
        main,
        "read_notebook_snapshot",
        forbidden
    )

    paths = [
        "/api/meta",
        "/api/analytics",
        "/api/quality",
        "/api/data-readiness",
        "/api/model/predict-h7?respondent_id=FIXTURE-A",
        "/api/model/evaluation-h7",
        "/api/data/export/daily"
    ]

    for path in paths:
        response = api.get(
            path,
            headers=auth(token) if token else {}
        )

        assert response.status_code == status
        assert "FIXTURE-A" not in response.text
        assert "PRIVATE-FIXTURE" not in response.text
        assert "prediction_eligibility" not in response.json()


# ============================================================
# METADATA DAN ANALITIK
# ============================================================

def test_actual_metadata(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/meta",
        headers=auth()
    )

    assert response.status_code == 200

    data = response.json()

    assert data["source_kind"] == "actual"
    assert data["available"] is True
    assert data["participants"] == 2
    assert data["daily_records"] == 3
    assert data["session_records"] == 6
    assert data["capabilities"]["analytics"] is True

    assert "PRIVATE-FIXTURE" not in response.text


def test_metadata_eligible_selection_uses_history_rules_without_inference(cp4_api, monkeypatch):
    api, snapshot, release = cp4_api
    monkeypatch.setattr(release.model, "predict", lambda *args: pytest.fail("Metadata must not run inference"))
    response = api.get("/api/meta", headers=auth())
    assert response.status_code == 200
    eligibility = response.json()["prediction_eligibility"]
    assert {k: v for k, v in eligibility.items() if k != "respondent_checks"} == {
        "origin_date": "2026-01-10", "cutoff": "2026-01-11T00:00:00+07:00",
        "target_date": "2026-01-17", "eligible_ids": ["FIXTURE-A"],
        "eligible_count": 1, "total_respondents": 2,
        "reason_counts": {"UNKNOWN_TO_MODEL": 1}
    }
    assert "morning_sbp_avg" not in eligibility
    checks = {item["respondent_id"]: item for item in eligibility["respondent_checks"]}
    assert checks["FIXTURE-A"]["eligible"] is True
    assert checks["FIXTURE-B"]["reason_codes"] == ["UNKNOWN_TO_MODEL"]
    snapshot.daily.loc[0, "flag_timestamp_conflict"] = True
    changed = api.get("/api/meta", headers=auth()).json()["prediction_eligibility"]
    assert changed["eligible_ids"] == [] and changed["eligible_count"] == 0
    assert changed["reason_counts"] == {"TIMESTAMP_CONFLICT": 1, "UNKNOWN_TO_MODEL": 1}
    check = next(item for item in changed["respondent_checks"] if item["respondent_id"] == "FIXTURE-A")
    assert check["history_issues"][0]["reason_codes"] == ["TIMESTAMP_CONFLICT"]


def test_metadata_eligibility_is_unknown_when_model_unavailable(cp4_api, monkeypatch):
    api, _, _ = cp4_api
    monkeypatch.setattr(main, "configured_release", lambda request: None)
    response = api.get("/api/meta", headers=auth())
    assert response.status_code == 200
    assert response.json()["prediction_eligibility"] is None
    assert response.json()["capabilities"]["prediction_h7"] is False


def test_actual_analytics_and_date_filter(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/analytics",
        headers=auth()
    )

    assert response.status_code == 200

    data = response.json()

    assert data["contract_version"] == "cp4-eda-v1"
    assert data["available"] is True
    assert data["summary"]["n_catatan"] == 3
    assert data["respondent_summary"] is None
    assert "PRIVATE-FIXTURE" not in response.text

    filtered = api.get(
        "/api/analytics",
        params={"start_date": "2026-01-10"},
        headers=auth()
    )

    assert filtered.status_code == 200
    assert filtered.json()["summary"]["n_catatan"] == 1


def test_authorized_respondent_summary(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/analytics",
        params={"include_respondents": True},
        headers=auth()
    )

    assert response.status_code == 200

    assert (
        response.json()["respondent_summary"]
        is not None
    )


def test_actual_quality(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/quality",
        headers=auth()
    )

    assert response.status_code == 200

    data = response.json()

    assert data["available"] is True
    assert data["quality"]["n_catatan"] == 3
    assert data["quality"]["flags"]["flag_needs_review"] == 1


# ============================================================
# PREDIKSI H+7
# ============================================================

def test_prediction_h7_four_targets(cp4_api, monkeypatch):
    api, _, release = cp4_api

    calls = []

    def fake_predict(x):
        calls.append(x)
        return [[119.5, 79.5, 131.25, 84.5]]

    monkeypatch.setattr(
        release.model,
        "predict",
        fake_predict
    )

    response = api.get(
        "/api/model/predict-h7",
        params={"respondent_id": "FIXTURE-A"},
        headers=auth()
    )

    assert response.status_code == 200
    assert len(calls) == 1

    data = response.json()

    assert data["contract_version"] == "cp4-h7-v1"
    assert data["available"] is True
    assert data["eligible"] is True
    assert data["history_days"] == 3
    assert data["horizon_days"] == 7
    assert data["target_date"] == "2026-01-17"

    assert data["prediction"] == {
        "morning_sbp_avg": 119.5,
        "morning_dbp_avg": 79.5,
        "evening_sbp_avg": 131.25,
        "evening_dbp_avg": 84.5
    }

    assert set(data["category"]) == {
        "Pagi", "Malam"
    }
    assert len(data["history_daily"]) == 3
    assert data["last_observed"]["date"] == data["origin_date"]
    assert data["last_observed"]["morning_sbp_avg"] == 122.5
    assert data["actual_at_target"] is None
    assert data["actual_error"] is None
    assert data["predicted_change_from_origin"]["morning_sbp_avg"] == -3.0
    assert all(set(row) == {"date", *data["prediction"]} for row in data["history_daily"])


def test_unknown_respondent(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/model/predict-h7",
        params={"respondent_id": "UNKNOWN-FIXTURE"},
        headers=auth()
    )

    assert response.status_code == 404

    data = response.json()

    assert data["error_code"] == "UNKNOWN_RESPONDENT"
    assert data["prediction"] is None
    assert data["eligible"] is False


def test_invalid_model_output(cp4_api, monkeypatch):
    api, _, release = cp4_api

    monkeypatch.setattr(
        release.model,
        "predict",
        lambda x: [[70, 80, 120, 80]]
    )

    response = api.get(
        "/api/model/predict-h7",
        params={"respondent_id": "FIXTURE-A"},
        headers=auth()
    )

    assert response.status_code == 503

    data = response.json()

    assert data["error_code"] == "INVALID_MODEL_OUTPUT"
    assert data["eligible"] is True
    assert data["available"] is False
    assert data["prediction"] is None


def test_missing_release(cp4_api, monkeypatch):
    api, _, _ = cp4_api

    monkeypatch.setattr(
        main,
        "configured_release",
        lambda request: None
    )

    response = api.get(
        "/api/model/predict-h7",
        params={"respondent_id": "FIXTURE-A"},
        headers=auth()
    )

    assert response.status_code == 409

    assert (
        response.json()["error_code"]
        == "MODEL_UNAVAILABLE"
    )

    readiness = api.get(
        "/api/data-readiness",
        headers=auth()
    ).json()

    assert readiness["available"] is False

    assert (
        readiness["forecast_eligible_respondents"]
        is None
    )


def test_batch_mismatch(cp4_api):
    api, snapshot, _ = cp4_api

    snapshot.metadata["run_id"] = "different-batch"

    response = api.get(
        "/api/model/predict-h7",
        params={"respondent_id": "FIXTURE-A"},
        headers=auth()
    )

    assert response.status_code == 409
    assert response.json()["error_code"] == "BATCH_MISMATCH"


# ============================================================
# EVALUASI DAN DATA READINESS
# ============================================================

def test_evaluation_h7(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/model/evaluation-h7",
        headers=auth()
    )

    assert response.status_code == 200

    data = response.json()

    assert data["available"] is True
    assert data["validation_ranking"]
    assert data["test_summary"]
    assert data["test_per_target"]

    assert "FIXTURE-A" not in response.text


def test_actual_readiness(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/data-readiness",
        headers=auth()
    )

    assert response.status_code == 200

    data = response.json()

    assert data["available"] is True
    assert data["history_days"] == 3
    assert data["horizon_days"] == 7
    assert data["forecast_total_respondents"] == 2
    assert data["forecast_eligible_respondents"] == 1

    assert "FIXTURE-A" not in response.text


# ============================================================
# EKSPOR DAN PEMISAHAN SUMBER
# ============================================================

@pytest.mark.parametrize(
    "kind,count",
    [
        ("participants", 1),
        ("daily", 3),
        ("sessions", 6)
    ]
)
def test_actual_export(cp4_api, kind, count):
    api, _, _ = cp4_api

    response = api.get(
        f"/api/data/export/{kind}",
        headers=auth()
    )

    assert response.status_code == 200

    table = pd.read_csv(
        BytesIO(response.content)
    )

    assert len(table) == count

    assert list(table.columns) == (
        main.ACTUAL_EXPORT_FIELDS[kind]
    )


def test_unavailable_snapshot_does_not_fallback(
    cp4_api, monkeypatch
):
    api, _, _ = cp4_api

    monkeypatch.setattr(
        main,
        "read_notebook_snapshot",
        lambda db: NotebookSnapshot(
            False,
            "actual",
            "PROVENANCE_UNAVAILABLE"
        )
    )

    def forbidden(*args, **kwargs):
        pytest.fail("Fallback legacy tidak diizinkan.")

    for name in (
        "analytics",
        "frames",
        "metadata_payload"
    ):
        monkeypatch.setattr(
            main,
            name,
            forbidden
        )

    for path in (
        "/api/meta",
        "/api/analytics",
        "/api/quality",
        "/api/data-readiness"
    ):
        response = api.get(
            path,
            headers=auth()
        )

        assert response.status_code == 200
        assert response.json()["available"] is False

    export = api.get(
        "/api/data/export/daily",
        headers=auth()
    )

    assert export.status_code == 409


def test_legacy_prediction_refuses_actual_source(cp4_api):
    api, _, _ = cp4_api

    response = api.get(
        "/api/model/predict",
        params={"respondent_id": "FIXTURE-A"},
        headers=auth()
    )

    assert response.status_code == 409
    assert response.json()["error_code"] == "SOURCE_NOT_SYNTHETIC"

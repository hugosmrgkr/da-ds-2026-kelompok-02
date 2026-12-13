"""Public-release contract tests with fictional artifacts and fixture sessions."""

from datetime import date, timedelta
from hashlib import sha256
import json

from sqlalchemy.orm import Session
from starlette.datastructures import State

from app import main
from app.models import SourceState
from app.public_release import FIXTURE_PATH, FIXTURE_SHA256, load_release, load_review_candidate
from test_cp3_stage1 import client, loaded
from test_hybrid_public_demo import hybrid
from test_p2_security import ADMIN, VIEWER, auth
import pytest


@pytest.fixture
def public(hybrid, monkeypatch):
    monkeypatch.setenv("PUBLIC_CP4_ENABLED", "true")
    release, failure = load_release(FIXTURE_PATH, FIXTURE_SHA256, fixture=True)
    assert failure is None
    monkeypatch.setattr(main.app, "state", State({"public_release": release, "public_release_error": None}))
    return hybrid


def test_public_contract_and_unchanged_fixture_metrics(public):
    fixture = json.loads(FIXTURE_PATH.read_bytes())
    assert public.get("/api/meta").json() == {
        "dashboard_mode": "public_cp4", "access_mode": "public_demo", "access_role": "public",
    }
    meta = public.get("/api/public/v1/meta").json()
    assert meta["contract_version"] == "cp4-public-v1"
    assert meta["source_kind"] == "synthetic_fixture"
    assert meta["capabilities"] == {"eda": True, "evaluation_h7": True, "demo_h7": True}
    eda = public.get("/api/public/v1/eda").json()
    assert eda["eda"]["summary"] == {"n_complete_bp_sessions": None, **fixture["eda"]["summary"]}
    assert eda["period"] == fixture["period"]
    assert all(row["n_responden"] == eda["eda"]["summary"]["n_responden"] for row in eda["eda"]["daily_trend"])
    evaluation = public.get("/api/public/v1/evaluation-h7").json()
    original = fixture["evaluation_h7"]
    served = evaluation["evaluation"]
    assert served["test_per_target"] == []
    for split in ("validation_ranking", "test_summary"):
        assert served[split] == [
            {"macro_mae_rata_responden_mmhg": None, **row} for row in original[split]
        ]
    assert {key: value for key, value in served.items() if key not in {"validation_ranking", "test_summary", "test_per_target"}} == {
        key: value for key, value in original.items() if key not in {"validation_ranking", "test_summary"}
    }
    assert eda["release_id"] == evaluation["release_id"] == meta["release_id"]
    assert public.post("/api/public/v1/eda").status_code == 401
    assert public.get("/api/public/v1/export").status_code == 401
    for path in ("/api/analytics", "/api/model/comparison", "/api/model/predict?respondent_id=SIM001"):
        assert public.get(path).status_code == 401
        assert public.get(path, headers=auth(VIEWER)).status_code == 403
    assert public.get("/api/analytics", headers=auth(ADMIN)).status_code == 200


def test_public_demo_is_fictional_and_has_four_targets(public):
    payload = public.get("/api/public/v1/demo-h7").json()
    origin = date.fromisoformat(payload["origin_date"])
    assert payload["source_kind"] == "synthetic_illustration"
    assert date.fromisoformat(payload["target_date"]) == origin + timedelta(days=7)
    assert [row["date"] for row in payload["history_daily"]] == [
        (origin - timedelta(days=i)).isoformat() for i in (2, 1, 0)
    ]
    assert set(payload["prediction"]) == {
        "morning_sbp_avg", "morning_dbp_avg", "evening_sbp_avg", "evening_dbp_avg",
    }


@pytest.mark.parametrize("key", ["respondent_id", "start_date", "city", "include_respondents", "session"])
def test_public_filter_probes_are_rejected_without_reflection(public, key):
    response = public.get("/api/public/v1/eda", params={key: "private-marker"})
    assert response.status_code == 422
    assert "private-marker" not in response.text


@pytest.mark.parametrize("reason", ["RELEASE_UNAVAILABLE", "RELEASE_INVALID"])
def test_missing_or_invalid_release_fails_without_fallback(public, reason):
    main.app.state.public_release = None
    main.app.state.public_release_error = reason
    for route, key in [("eda", "eda"), ("evaluation-h7", "evaluation")]:
        response = public.get("/api/public/v1/" + route).json()
        assert response["available"] is False
        assert response["reason_code"] == reason
        assert response[key] is None
    assert public.get("/api/public/v1/demo-h7").json()["available"]


@pytest.mark.parametrize("change", ["small_n", "partial_day", "outlier_field", "individual", "missing_review", "small_eval", "mixed_eval", "small_complement"])
def test_release_loader_rejects_unsafe_or_unapproved_payload(tmp_path, change):
    data = json.loads(FIXTURE_PATH.read_bytes())
    if change == "small_n":
        data["eda"]["daily_trend"][0]["n_responden"] = 2
    elif change == "partial_day":
        data["eda"]["daily_trend"].pop()
    elif change == "outlier_field":
        data["eda"]["daily_trend"][0]["min_sbp"] = 110
    elif change == "individual":
        data["eda"]["correlations"][0]["respondent_id"] = "private-marker"
    elif change == "missing_review":
        data["source_kind"] = "approved_aggregate"
    elif change == "small_eval":
        data["evaluation_h7"]["test_respondents"] = 2
    elif change == "mixed_eval":
        data["evaluation_h7"]["test_respondents"] = 7
    else:
        data["evaluation_h7"]["test_target_records"] = 9
    path = tmp_path / "release.json"
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    assert load_release(path, sha256(raw).hexdigest(), fixture=change != "missing_review") == (None, "RELEASE_INVALID")


def test_release_pin_and_review_gate(tmp_path):
    assert load_release(FIXTURE_PATH, "0" * 64, fixture=True) == (None, "RELEASE_INVALID")
    assert load_release(FIXTURE_PATH, FIXTURE_SHA256) == (None, "RELEASE_INVALID")
    data = json.loads(FIXTURE_PATH.read_bytes())
    data.update(source_kind="approved_aggregate", disclosure_review="fictional-review")
    path = tmp_path / "approved-contract-fixture.json"
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    release, failure = load_release(path, sha256(raw).hexdigest())
    assert failure is None
    assert release.eda.model_dump()["summary"] == {"n_complete_bp_sessions": None, **data["eda"]["summary"]}
    assert release.evaluation_h7.test_summary[0].macro_mae_mmhg == data["evaluation_h7"]["test_summary"][0]["macro_mae_mmhg"]


def test_review_candidate_is_rejected_by_hosting_loader_and_routes(tmp_path, public):
    data = json.loads(FIXTURE_PATH.read_bytes())
    data["source_kind"] = "review_candidate"
    path = tmp_path / "review-candidate.json"
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    pin = sha256(raw).hexdigest()
    assert load_release(path, pin) == (None, "RELEASE_INVALID")
    assert load_release(path, pin, fixture=True) == (None, "RELEASE_INVALID")
    release, error = load_review_candidate(path, pin)
    assert error is None
    main.app.state.public_release = release
    response = public.get("/api/public/v1/eda").json()
    assert response["reason_code"] == "RELEASE_INVALID"
    assert response["eda"] is None


def test_admin_session_is_independent_and_actual_stays_blocked(public, warehouse_engine, monkeypatch):
    monkeypatch.setenv("AUTH_FAIL_LIMIT_PER_MINUTE", "1")
    with Session(warehouse_engine) as db:
        state = db.get(SourceState, 1)
        state.source_kind = "actual"
        db.commit()
    assert public.get("/api/admin/session").status_code == 401
    assert public.get("/api/admin/session", headers=auth(VIEWER)).status_code == 403
    assert public.get("/api/admin/session", headers=auth("wrong-fixture")).status_code == 401
    assert public.get("/api/admin/session", headers=auth("wrong-fixture")).status_code == 429
    assert public.get("/api/admin/session", headers=auth(ADMIN)).json() == {"access_role": "admin"}
    assert public.get("/api/meta", headers=auth(ADMIN)).status_code == 403
    assert public.get("/api/data/export/sessions", headers=auth(ADMIN)).status_code == 403
    assert public.get("/api/public/v1/eda").json()["source_kind"] == "synthetic_fixture"

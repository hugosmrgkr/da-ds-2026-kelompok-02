"""Hybrid access regression tests; fixture DB only, never Neon or the live warehouse."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import security
from app.models import Participant, SourceState
from test_cp3_stage1 import client, loaded
from test_p2_security import ADMIN, VIEWER, auth, set_env


@pytest.fixture
def hybrid(loaded, monkeypatch):
    set_env(monkeypatch, PUBLIC_DEMO_ACCESS='true', ALLOW_ACTUAL_DATA_VIEW='false')
    security.validate_runtime_config()
    security.reset_state()
    yield loaded
    security.reset_state()


def test_public_reads_and_admin_boundary(hybrid):
    response = hybrid.get('/api/meta')
    assert response.status_code == 200, response.text
    assert response.json()['source_kind'] == 'synthetic'
    assert response.json()['access_mode'] == 'public_demo'
    assert response.json()['access_role'] == 'public'
    assert response.headers['cache-control'] == 'no-store'
    assert hybrid.get('/api/analytics').status_code == 200
    assert hybrid.get('/api/model/baseline').status_code == 200
    assert hybrid.get('/api/model/comparison').status_code == 200
    participant_id = response.json()['respondent_ids'][0]
    for path in ('/api/model/predict', '/api/model/predict-baseline'):
        assert hybrid.get(path, params={'respondent_id': participant_id}).status_code == 200
    assert hybrid.get('/health').status_code == 200
    assert hybrid.get('/api/health').status_code == 200
    for path in ('/api/data-readiness', '/api/quality', '/api/data/export/sessions'):
        assert hybrid.get(path).status_code == 401
        assert hybrid.get(path, headers=auth(VIEWER)).status_code == 403
        assert hybrid.get(path, headers=auth(ADMIN)).status_code == 200
    assert hybrid.get('/api/meta', headers=auth(ADMIN)).json()['access_role'] == 'admin'
    assert hybrid.get('/api/meta', headers=auth(VIEWER)).json()['access_role'] == 'viewer'
    assert hybrid.get('/api/meta', headers=auth('wrong-token')).status_code == 401
    assert hybrid.post('/api/analytics').status_code == 401
    assert hybrid.get('/api/model/evaluation-h7').status_code == 401
    assert hybrid.get('/api/unknown-new-endpoint').status_code == 401


def test_only_invalid_credentials_consume_auth_failure_limit(hybrid, monkeypatch):
    monkeypatch.setenv('AUTH_FAIL_LIMIT_PER_MINUTE', '1')
    assert hybrid.get('/api/quality').status_code == 401
    assert hybrid.get('/api/meta', headers=auth('wrong-token')).status_code == 401
    assert hybrid.get('/api/meta', headers=auth('wrong-token')).status_code == 429
    assert hybrid.get('/api/meta').status_code == 200
    assert hybrid.get('/api/quality', headers=auth(ADMIN)).status_code == 200


def test_actual_source_denied_even_to_admin(hybrid, warehouse_engine):
    with Session(warehouse_engine) as db:
        state = db.get(SourceState, 1)
        state.source_kind = 'actual'
        state.source_name = 'PRIVATE-TEST-MARKER'
        db.commit()
    for path in ('/api/meta', '/api/analytics', '/api/model/comparison'):
        for headers in ({}, auth(ADMIN), auth(VIEWER)):
            response = hybrid.get(path, headers=headers)
            assert response.status_code == 403, response.text
            assert 'PRIVATE-TEST-MARKER' not in response.text
    assert hybrid.get('/api/data/export/sessions', headers=auth(ADMIN)).status_code == 403


def test_mislabeled_participant_blocked_before_reads(hybrid, warehouse_engine):
    with Session(warehouse_engine) as db:
        participant = db.scalar(select(Participant).limit(1))
        participant.respondent_id = 'PRIVATE-TEST-MARKER'
        db.commit()
    for headers in ({}, auth(ADMIN)):
        response = hybrid.get('/api/meta', headers=headers)
        assert response.status_code == 403
        assert 'PRIVATE-TEST-MARKER' not in response.text


def test_flag_off_keeps_existing_token_mode(hybrid, monkeypatch):
    monkeypatch.setenv('PUBLIC_DEMO_ACCESS', 'false')
    assert hybrid.get('/api/meta').status_code == 401
    assert hybrid.get('/api/meta', headers=auth(VIEWER)).status_code == 200


def test_hybrid_refuses_actual_permission(monkeypatch):
    set_env(monkeypatch, PUBLIC_DEMO_ACCESS='true', ALLOW_ACTUAL_DATA_VIEW='true')
    with pytest.raises(RuntimeError, match='PUBLIC_DEMO_ACCESS'):
        security.validate_runtime_config()

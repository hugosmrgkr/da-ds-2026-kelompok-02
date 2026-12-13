
"""Pengujian keamanan backend Toba Health Insight.

Mencakup autentikasi token, otorisasi peran,
rate limiting, header keamanan, konfigurasi produksi,
dan perlindungan akses data aktual CP4.
"""

import pytest

from sqlalchemy.orm import Session
from app import security, main
from app.models import SourceState
from test_cp3_stage1 import client, loaded


# ============================================================
# KONFIGURASI PENGUJIAN
# ============================================================

VIEWER = 'viewer-token-contoh-123'
ADMIN = 'admin-token-contoh-456'


@pytest.fixture
def secured(loaded, monkeypatch):
    security.reset_state()

    monkeypatch.setenv('AUTH_MODE', 'token')

    monkeypatch.setenv(
        'VIEWER_TOKEN_SHA256',
        security.sha256_hex(VIEWER)
    )

    monkeypatch.setenv(
        'ADMIN_TOKEN_SHA256',
        security.sha256_hex(ADMIN)
    )

    yield loaded

    security.reset_state()


def auth(token):
    return {
        'Authorization': f'Bearer {token}'
    }


# ============================================================
# PENGUJIAN AUTENTIKASI
# ============================================================

def test_dev_default_is_open_and_health_is_always_public(
    loaded, monkeypatch
):
    assert loaded.get('/api/meta').status_code == 200

    monkeypatch.setenv('AUTH_MODE', 'token')

    assert loaded.get('/health').status_code == 200
    assert loaded.get('/api/health').status_code == 200


def test_token_mode_rejects_missing_or_wrong_token(
    secured, monkeypatch
):
    monkeypatch.setenv(
        'AUTH_FAIL_LIMIT_PER_MINUTE', '100'
    )

    paths = [
        '/api/meta',
        '/api/analytics',
        '/api/model/comparison',
        '/api/model/predict?respondent_id=SIM001'
    ]

    for path in paths:
        assert secured.get(path).status_code == 401

        assert secured.get(
            path,
            headers=auth('salah')
        ).status_code == 401

        assert secured.get(
            path,
            headers={'Authorization': 'Basic abc'}
        ).status_code == 401


# ============================================================
# PENGUJIAN OTORISASI VIEWER DAN ADMIN
# ============================================================

def test_viewer_can_read_but_not_export_or_see_quality(
    secured
):
    assert secured.get(
        '/api/meta',
        headers=auth(VIEWER)
    ).status_code == 200

    assert secured.get(
        '/api/analytics',
        headers=auth(VIEWER)
    ).status_code == 200

    assert secured.get(
        '/api/data/export/sessions',
        headers=auth(VIEWER)
    ).status_code == 403

    assert secured.get(
        '/api/quality',
        headers=auth(VIEWER)
    ).status_code == 403


def test_admin_can_export_and_read_quality(secured):
    assert secured.get(
        '/api/data/export/sessions',
        headers=auth(ADMIN)
    ).status_code == 200

    assert secured.get(
        '/api/quality',
        headers=auth(ADMIN)
    ).status_code == 200

    assert secured.get(
        '/api/analytics',
        headers=auth(ADMIN)
    ).status_code == 200


# ============================================================
# PENGUJIAN RATE LIMITING
# ============================================================

def test_failed_auth_is_rate_limited_and_valid_token_still_counts_normally(
    secured, monkeypatch
):
    monkeypatch.setenv(
        'AUTH_FAIL_LIMIT_PER_MINUTE', '3'
    )

    codes = [
        secured.get(
            '/api/meta',
            headers=auth('salah')
        ).status_code

        for _ in range(6)
    ]

    assert codes[:3] == [401, 401, 401]
    assert 429 in codes[3:]


def test_general_rate_limit_returns_429(
    loaded, monkeypatch
):
    security.reset_state()

    monkeypatch.setenv(
        'RATE_LIMIT_PER_MINUTE', '5'
    )

    codes = [
        loaded.get('/api/meta').status_code
        for _ in range(8)
    ]

    security.reset_state()

    assert codes[:5] == [200] * 5
    assert codes[-1] == 429


# ============================================================
# PENGUJIAN SECURITY HEADERS DAN CORS
# ============================================================

def test_security_headers_and_no_store(loaded):
    response = loaded.get('/api/meta')

    assert (
        response.headers['x-content-type-options']
        == 'nosniff'
    )

    assert (
        response.headers['x-frame-options']
        == 'DENY'
    )

    assert (
        response.headers['cache-control']
        == 'no-store'
    )

    assert (
        response.headers['referrer-policy']
        == 'no-referrer'
    )


def test_mutating_methods_are_not_exposed(secured):
    for method in ('post', 'put', 'delete', 'patch'):
        response = getattr(secured, method)(
            '/api/analytics',
            headers=auth(ADMIN)
        )

        assert response.status_code == 405


def test_cors_allows_only_configured_origins(loaded):
    allowed = loaded.get(
        '/api/meta',
        headers={'Origin': 'http://localhost:8080'}
    )

    denied = loaded.get(
        '/api/meta',
        headers={'Origin': 'https://jahat.example'}
    )

    assert (
        allowed.headers.get('access-control-allow-origin')
        == 'http://localhost:8080'
    )

    assert (
        'access-control-allow-origin'
        not in denied.headers
    )


# ============================================================
# PENGUJIAN KONFIGURASI PRODUKSI
# ============================================================

GOOD = dict(
    APP_ENV='production',
    AUTH_MODE='token',
    DATABASE_URL=(
        'postgresql+psycopg://'
        'toba:Kuat-Dan-Panjang-1@db:5432/toba_health'
    ),
    CORS_ORIGINS='https://dashboard.contoh.ac.id',
    ENABLE_IMPORT='false'
)


def set_env(monkeypatch, **overrides):
    values = {
        **GOOD,
        'VIEWER_TOKEN_SHA256': security.sha256_hex(VIEWER),
        'ADMIN_TOKEN_SHA256': security.sha256_hex(ADMIN),
        **overrides
    }

    for key, value in values.items():
        if value is not None:
            monkeypatch.setenv(key, value)

        else:
            monkeypatch.delenv(
                key,
                raising=False
            )


def test_production_guard_accepts_safe_config(
    monkeypatch
):
    set_env(monkeypatch)

    security.validate_runtime_config()


@pytest.mark.parametrize('override', [
    dict(AUTH_MODE='off'),

    dict(VIEWER_TOKEN_SHA256='abc'),

    dict(ADMIN_TOKEN_SHA256=None),

    dict(
        DATABASE_URL=(
            'postgresql+psycopg://'
            'toba:change-me-local-only@db/toba_health'
        )
    ),

    dict(DATABASE_URL=None),

    dict(CORS_ORIGINS='*'),

    dict(CORS_ORIGINS='http://localhost:8080'),

    dict(CORS_ORIGINS=None),

    dict(ENABLE_IMPORT='true')
])
def test_production_guard_refuses_unsafe_config(
    monkeypatch, override
):
    set_env(monkeypatch, **override)

    with pytest.raises(RuntimeError):
        security.validate_runtime_config()


def test_same_viewer_and_admin_token_refused(
    monkeypatch
):
    set_env(
        monkeypatch,
        ADMIN_TOKEN_SHA256=security.sha256_hex(VIEWER)
    )

    with pytest.raises(RuntimeError):
        security.validate_runtime_config()


def test_development_is_not_blocked_by_guard(
    monkeypatch
):
    monkeypatch.setenv(
        'APP_ENV', 'development'
    )

    monkeypatch.setenv(
        'AUTH_MODE', 'off'
    )

    security.validate_runtime_config()


# ============================================================
# CP4 — PENGUJIAN KEAMANAN DATA AKTUAL
# ============================================================

# Seluruh pengujian menggunakan fixture sintetis.
# Label sumber diubah menjadi actual hanya untuk
# menguji mekanisme kontrol akses.

ACTUAL_PATHS = (
    '/api/meta',
    '/api/analytics',
    '/api/quality',
    '/api/data-readiness',
    '/api/model/baseline',
    '/api/model/predict-baseline?respondent_id=FIXTURE-001',
    '/api/model/comparison',
    '/api/model/predict?respondent_id=FIXTURE-001',
    '/api/data/export/sessions',
    '/api/data/export/daily',
    '/api/data/export/participants'
)


@pytest.fixture
def actual_fixture(
    loaded,
    warehouse_engine,
    monkeypatch
):
    security.reset_state()

    monkeypatch.setenv(
        'APP_ENV', 'development'
    )

    monkeypatch.setenv(
        'AUTH_MODE', 'off'
    )

    monkeypatch.setenv(
        'ALLOW_ACTUAL_DATA_VIEW', 'true'
    )

    monkeypatch.setenv(
        'VIEWER_TOKEN_SHA256',
        security.sha256_hex(VIEWER)
    )

    monkeypatch.setenv(
        'ADMIN_TOKEN_SHA256',
        security.sha256_hex(ADMIN)
    )

    # Mengubah identitas sumber pada database fixture.
    # Tidak menggunakan warehouse utama.

    with Session(warehouse_engine) as db:
        state = db.get(SourceState, 1)

        state.source_kind = 'actual'

        state.source_name = 'PRIVATE-FIXTURE-NAME'

        state.quality_json = (
            '{"private_marker":"PRIVATE-FIXTURE-QUALITY"}'
        )

        db.commit()

    def must_not_read(*args, **kwargs):
        pytest.fail(
            'Akses aktual tidak boleh membaca '
            'data atau metadata legacy.'
        )

    for name in (
        'frames',
        'analytics',
        'metadata_payload'
    ):
        monkeypatch.setattr(
            main,
            name,
            must_not_read
        )

    yield loaded

    security.reset_state()


def assert_access_error(
    response,
    status,
    code
):
    assert response.status_code == status, response.text

    payload = response.json()

    assert payload['error_code'] == code

    assert set(payload) == {
        'detail',
        'error_code'
    }

    # Memastikan informasi privat tidak muncul
    # dalam respons kesalahan.

    assert 'PRIVATE-FIXTURE' not in response.text

    assert 'FIXTURE-001' not in response.text

    assert (
        response.headers['cache-control']
        == 'no-store'
    )

    if status == 401:
        assert (
            response.headers['www-authenticate']
            == 'Bearer'
        )


# ------------------------------------------------------------
# Auth off tidak boleh membuka data aktual.
# ------------------------------------------------------------

def test_cp4_actual_flag_alone_never_grants_access(
    actual_fixture
):
    for path in ACTUAL_PATHS:
        response = actual_fixture.get(
            path,
            headers=auth(ADMIN)
        )

        assert_access_error(
            response,
            401,
            'AUTH_REQUIRED'
        )


# ------------------------------------------------------------
# Data aktual membutuhkan token valid dan role admin.
# ------------------------------------------------------------

@pytest.mark.parametrize('token,status,code', [
    (None, 401, 'AUTH_REQUIRED'),
    ('wrong-token', 401, 'AUTH_REQUIRED'),
    (VIEWER, 403, 'ACCESS_DENIED')
])
def test_cp4_actual_requires_admin(
    actual_fixture,
    monkeypatch,
    token,
    status,
    code
):
    monkeypatch.setenv(
        'AUTH_MODE', 'token'
    )

    monkeypatch.setenv(
        'AUTH_FAIL_LIMIT_PER_MINUTE', '100'
    )

    headers = auth(token) if token else {}

    for path in ACTUAL_PATHS:
        response = actual_fixture.get(
            path,
            headers=headers
        )

        assert_access_error(
            response,
            status,
            code
        )


# ------------------------------------------------------------
# Admin tetap membutuhkan izin akses aktual.
# ------------------------------------------------------------

def test_cp4_actual_admin_still_requires_permission(
    actual_fixture,
    monkeypatch
):
    monkeypatch.setenv(
        'AUTH_MODE', 'token'
    )

    monkeypatch.setenv(
        'ALLOW_ACTUAL_DATA_VIEW', 'false'
    )

    for path in ACTUAL_PATHS:
        response = actual_fixture.get(
            path,
            headers=auth(ADMIN)
        )

        assert_access_error(
            response,
            403,
            'ACCESS_DENIED'
        )


# ------------------------------------------------------------
# Konfigurasi hash token tidak valid harus ditolak.
# ------------------------------------------------------------

@pytest.mark.parametrize('viewer_hash', [
    'invalid',
    security.sha256_hex(ADMIN)
])
def test_cp4_actual_refuses_invalid_or_shared_role_hashes(
    actual_fixture,
    monkeypatch,
    viewer_hash
):
    monkeypatch.setenv(
        'AUTH_MODE', 'token'
    )

    monkeypatch.setenv(
        'VIEWER_TOKEN_SHA256',
        viewer_hash
    )

    response = actual_fixture.get(
        '/api/meta',
        headers=auth(ADMIN)
    )

    assert_access_error(
        response,
        403,
        'ACCESS_DENIED'
    )


# ------------------------------------------------------------
# Tidak ada fallback aktual ke layanan sintetis.
# ------------------------------------------------------------

def test_cp4_authorized_actual_does_not_fall_back_to_legacy(
    actual_fixture,
    monkeypatch
):
    monkeypatch.setenv("AUTH_MODE", "token")

    for path in ACTUAL_PATHS:
        response = actual_fixture.get(
            path,
            headers=auth(ADMIN)
        )

        if path.startswith("/api/data/export/"):
            assert response.status_code == 409

            assert response.json()["error_code"] in (
                "PROVENANCE_UNAVAILABLE",
                "INVALID_SNAPSHOT",
                "BATCH_MISMATCH"
            )

        elif path.startswith("/api/model/predict"):
            assert_access_error(
                response,
                409,
                "SOURCE_NOT_SYNTHETIC"
            )

        else:
            assert response.status_code == 200
            assert response.json()["available"] is False

        assert "PRIVATE-FIXTURE" not in response.text

# ------------------------------------------------------------
# Otorisasi dilakukan sebelum validasi parameter sensitif.
# ------------------------------------------------------------

def test_cp4_actual_guard_runs_before_parameter_validation(
    actual_fixture
):
    paths = (
        '/api/analytics?start_date=FIXTURE-001',
        '/api/model/predict?respondent_id=FIXTURE-001&asof_date=invalid',
        '/api/data/export/FIXTURE-001'
    )

    for path in paths:
        response = actual_fixture.get(path)

        assert_access_error(
            response,
            401,
            'AUTH_REQUIRED'
        )

    for path in (
        '/health',
        '/api/health'
    ):
        response = actual_fixture.get(path)

        assert response.status_code == 200

        assert set(response.json()) == {
            'status',
            'version',
            'database'
        }


# ------------------------------------------------------------
# Warehouse berisi data tanpa identitas sumber yang valid
# tidak boleh dianggap sebagai demo sintetis.
# ------------------------------------------------------------

@pytest.mark.parametrize('kind', [
    None,
    'unknown',
    'empty'
])
def test_cp4_unclassified_nonempty_source_is_denied(
    loaded,
    warehouse_engine,
    monkeypatch,
    kind
):
    security.reset_state()

    monkeypatch.setenv(
        'AUTH_MODE', 'off'
    )

    with Session(warehouse_engine) as db:
        state = db.get(SourceState, 1)

        if kind is None:
            db.delete(state)

        else:
            state.source_kind = kind

        db.commit()

    assert_access_error(
        loaded.get('/api/meta'),
        403,
        'ACCESS_DENIED'
    )

    assert_access_error(
        loaded.get('/api/data-readiness'),
        403,
        'ACCESS_DENIED'
    )

    security.reset_state()

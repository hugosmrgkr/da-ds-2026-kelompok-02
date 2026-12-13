
"""Toba Health Insight API — CP4 integration."""

from contextlib import asynccontextmanager
from datetime import date, datetime
from io import BytesIO
import json
import math
import os
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd

from fastapi import FastAPI, Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse

from sqlalchemy.orm import Session
from sqlalchemy import select, exists, text
from sqlalchemy.exc import SQLAlchemyError

from .db import Base, engine, SessionLocal, get_db
from .models import SourceState, Participant, DailyBehavior, BPSession
from . import security
from .public_release import router as public_release_router

from .analytics_v2 import (
    analytics,
    frames,
    metadata_payload,
    EXPORT_FIELDS,
    AGE_GROUPS,
    age_band
)

from .notebook_read import (
    NotebookSnapshot,
    read_notebook_snapshot
)

from .notebook_analytics import analytics_notebook
from .prediction_h7 import prediction_eligibility_h7

from .data_readiness import (
    build_readiness,
    build_h7_readiness
)

from .h7_api import (
    load_configured_release,
    predict_h7_response,
    evaluation_h7_response,
    prediction_error,
    ERROR_MESSAGES
)


# ============================================================
# APPLICATION CONFIGURATION
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    security.validate_runtime_config()

    # Membuat tabel yang belum tersedia.
    # Tidak menjalankan ETL, seed, atau training.
    Base.metadata.create_all(bind=engine)

    # Satu release terverifikasi selama aplikasi berjalan.
    app.state.h7_release = load_configured_release()

    try:
        yield
    finally:
        app.state.h7_release = None


_secure = security.app_env() in security.SECURE_ENVS

app = FastAPI(
    title='Toba Health Insight API',
    version='2.1.0',
    lifespan=lifespan,
    docs_url=None if _secure else '/api/docs',
    redoc_url=None if _secure else '/api/redoc',
    openapi_url=None if _secure else '/api/openapi.json'
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=security.cors_origins(),
    allow_methods=['GET'],
    allow_headers=['Authorization', 'Content-Type']
)

app.middleware('http')(security.security_middleware)
app.include_router(public_release_router)


@app.get('/api/admin/session')
def admin_session(request: Request):
    role = getattr(request.state, 'role', None)
    if role is None:
        raise security.auth_required()
    if role != 'admin':
        raise security.access_denied()
    return {'access_role': role}


# ============================================================
# ERROR HANDLING
# ============================================================

@app.exception_handler(SQLAlchemyError)
async def database_unavailable(request, exc):
    return JSONResponse(
        status_code=503,
        content={
            'error_code': 'SERVICE_UNAVAILABLE',
            'detail': (
                'Warehouse tidak dapat dibaca. '
                'Periksa koneksi PostgreSQL dan skema; '
                'tidak ada data contoh yang digunakan sebagai pengganti.'
            )
        }
    )


@app.exception_handler(security.AccessError)
async def source_access_error(request, exc):
    return security.access_error_response(exc)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    """Mencegah input sensitif muncul pada respons validasi."""

    source_kind = getattr(
        request.state, 'source_kind', None
    )

    if source_kind == 'actual' or request.url.path in (
        '/api/model/predict-h7',
        '/api/model/evaluation-h7'
    ):
        return JSONResponse(
            status_code=422,
            content={
                'detail': 'Parameter permintaan tidak valid.',
                'error_code': 'INVALID_INPUT'
            }
        )

    return await request_validation_exception_handler(
        request, exc
    )


# ============================================================
# SOURCE AUTHORIZATION
# ============================================================

def authorize_source(
    request: Request,
    db: Session = Depends(get_db)
):
    """Otorisasi sebelum membaca data privat."""

    # Menggunakan advisory lock yang sama dengan ETL notebook.
    # Shared lock tetap memungkinkan request baca bersamaan.
    if db.get_bind().dialect.name == 'postgresql':
        db.execute(
            text(
                'SELECT pg_advisory_xact_lock_shared(73421031)'
            )
        )

    kind = db.scalar(
        select(SourceState.source_kind)
        .where(SourceState.id == 1)
    )

    request.state.source_kind = kind

    # Check the source and its participant IDs before any public or admin read.
    if security.public_demo_enabled():
        if kind != 'synthetic' or db.scalar(
            select(exists().where(~Participant.respondent_id.startswith('SIM')))
        ):
            raise security.access_denied()

    if kind in (None, 'empty'):
        if any(
            db.scalar(select(exists().select_from(model)))
            for model in (
                Participant,
                DailyBehavior,
                BPSession
            )
        ):
            raise security.access_denied()

        request.state.source_kind = 'empty'
        return 'empty'

    if kind == 'actual':
        security.require_actual_access(request)
        return kind

    if kind != 'synthetic':
        raise security.access_denied()

    return kind


def require_demo_source(
    kind: str = Depends(authorize_source)
):
    """Endpoint model legacy tidak melayani sumber aktual."""

    if kind == 'actual':
        raise security.AccessError(
            status_code=409,
            error_code='SOURCE_NOT_SYNTHETIC',
            detail=(
                'Endpoint ini hanya digunakan '
                'untuk model demo sintetis.'
            )
        )

    return kind


def configured_release(request: Request):
    return getattr(
        request.app.state, 'h7_release', None
    )


def active_model_dir():
    """Explicit demo release, separate from preserved historical artifacts."""
    default = Path(__file__).resolve().parents[2] / 'models' / 'demo_cp4'
    return Path(os.getenv('MODEL_DIR', str(default)))


def actual_snapshot(db):
    """Membaca satu snapshot aktual tervalidasi milik A1.

    Hanya boleh dipanggil setelah authorize_source().
    """

    snapshot = read_notebook_snapshot(db)

    if snapshot.source_kind != 'actual':
        return NotebookSnapshot(
            False,
            'actual',
            'BATCH_MISMATCH'
        )

    return snapshot


# ============================================================
# SAFE SERIALIZATION
# ============================================================

def json_safe(value):
    """Mengubah missing/non-finite menjadi JSON null."""

    if value is None or value is pd.NA or value is pd.NaT:
        return None

    if isinstance(value, np.generic):
        return json_safe(value.item())

    if isinstance(value, dict):
        return {
            str(key): json_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            json_safe(item)
            for item in value
        ]

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    if isinstance(value, float):
        return value if math.isfinite(value) else None

    if isinstance(value, (str, int, bool)):
        return value

    return None


def safe_snapshot_metadata(metadata):
    """Tidak meneruskan metadata internal secara keseluruhan."""

    fields = (
        'run_id',
        'source_kind',
        'data_version',
        'source_verified_independently'
    )

    return {
        field: json_safe(metadata.get(field))
        for field in fields
    }


def snapshot_reason(snapshot):
    reason = snapshot.reason_code

    if reason in (
        'SOURCE_NOT_ACTUAL',
        'PROVENANCE_UNAVAILABLE',
        'BATCH_MISMATCH',
        'INVALID_SNAPSHOT'
    ):
        return reason

    return 'INVALID_SNAPSHOT'


def unavailable_snapshot(snapshot):
    reason = snapshot_reason(snapshot)

    return {
        'source_kind': 'actual',
        'available': False,
        'reason_code': reason,
        'message': ERROR_MESSAGES[reason]
    }


# ============================================================
# HEALTH CHECK
# ============================================================

@app.get('/health')
@app.get('/api/health')
def health(db: Session = Depends(get_db)):
    db.execute(select(1))

    return {
        'status': 'ok',
        'version': '2.1.0',
        'database': db.bind.dialect.name
    }


# ============================================================
# ACTUAL METADATA
# ============================================================

def actual_metadata(snapshot, release):
    result = {
        'source_kind': 'actual',
        'source': 'DATA AKTUAL',
        'access_restricted': False,
        'available': snapshot.available,
        'contract_version': 'cp4-eda-v1',
        'data_version': None,
        'notebook_run_id': None,
        'source_verified_independently': None,
        'warehouse_empty': None,
        'participants': None,
        'daily_records': None,
        'session_records': None,
        'min_date': None,
        'max_date': None,
        'gender': [],
        'province': [],
        'city': [],
        'occupation': [],
        'education': [],
        'respondent_ids': [],
        'prediction_eligibility': None,
        'cities_by_province': {},
        'sessions': [],
        'age_groups': [],
        'capabilities': {
            'analytics': False,
            'respondent_detail': False,
            'prediction_h7': False,
            'evaluation_h7': False,
            'export': False
        },
        'reason_codes': {}
    }

    if not snapshot.available:
        reason = snapshot_reason(snapshot)

        result['reason_codes'] = {
            key: reason
            for key in result['capabilities']
        }

        result['message'] = ERROR_MESSAGES[reason]

        return result

    metadata = safe_snapshot_metadata(
        snapshot.metadata
    )

    profiles = snapshot.profiles
    daily = snapshot.daily
    sessions = snapshot.sessions

    dates = pd.to_datetime(
        daily['date'],
        errors='coerce'
    ).dropna()

    result.update({
        'data_version': metadata['data_version'],
        'notebook_run_id': metadata['run_id'],
        'source_verified_independently': (
            metadata['source_verified_independently']
        ),
        'participants': len(profiles),
        'daily_records': len(daily),
        'session_records': len(sessions),
        'warehouse_empty': daily.empty,
        'min_date': (
            dates.min().date().isoformat()
            if len(dates) else None
        ),
        'max_date': (
            dates.max().date().isoformat()
            if len(dates) else None
        )
    })

    for field in (
        'gender',
        'province',
        'city',
        'occupation',
        'education'
    ):
        result[field] = sorted(
            profiles[field].dropna().unique().tolist()
        )

    result['respondent_ids'] = sorted(
        profiles['respondent_id']
        .dropna().unique().tolist()
    )

    result['cities_by_province'] = {
        str(province): sorted(
            group['city'].dropna().unique().tolist()
        )
        for province, group in profiles.dropna(
            subset=['province']
        ).groupby('province')
    }

    result['age_groups'] = [
        label
        for label in AGE_GROUPS
        if label in set(
            profiles['age'].map(age_band)
        )
    ]

    result['sessions'] = [
        name
        for name in ('Pagi', 'Malam')
        if name in set(sessions['session'])
    ]

    evaluation = evaluation_h7_response(
        snapshot, release
    )

    model_available = bool(
        evaluation.get('available')
    )

    result['capabilities'].update({
        'analytics': True,
        'respondent_detail': True,
        'prediction_h7': model_available,
        'evaluation_h7': model_available,
        'export': True
    })

    if model_available:
        result['prediction_eligibility'] = prediction_eligibility_h7(snapshot, release)

    if not model_available:
        reasons = evaluation.get(
            'reason_codes',
            ['MODEL_UNAVAILABLE']
        )

        result['reason_codes'] = {
            'prediction_h7': reasons[0],
            'evaluation_h7': reasons[0]
        }

    result['message'] = (
        'DATA AKTUAL untuk penggunaan penelitian '
        'yang terotorisasi. Bukan diagnosis medis.'
    )

    return json_safe(result)


@app.get('/api/meta')
def metadata(
    request: Request,
    db: Session = Depends(get_db)
):
    role = getattr(request.state, 'role', 'public')
    if security.public_cp4_enabled() and role != 'admin':
        return {'access_mode': 'public_demo', 'access_role': role, 'dashboard_mode': 'public_cp4'}

    kind = authorize_source(request, db)
    if kind == 'actual':
        return actual_metadata(
            actual_snapshot(db),
            configured_release(request)
        )

    result = metadata_payload(db)
    if security.public_demo_enabled():
        result.update(
            access_mode='public_demo',
            access_role=role,
            dashboard_mode='public_cp4' if security.public_cp4_enabled() else 'synthetic_demo',
        )
    return result


# ============================================================
# QUERY FILTERS
# ============================================================

def query_args(
    start_date: date | None = None,
    end_date: date | None = None,
    province: str | None = None,
    education: str | None = None,
    city: str | None = None,
    gender: str | None = None,
    occupation: str | None = None,
    age_group: str | None = None,
    session: Literal['Pagi', 'Malam'] | None = None,
    respondent_id: str | None = Query(
        None, max_length=40
    )
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            422,
            'Tanggal awal lebih besar dari tanggal akhir'
        )

    if age_group and age_group not in AGE_GROUPS:
        raise HTTPException(
            422,
            'Kelompok usia tidak tersedia dalam definisi filter'
        )

    return dict(
        start_date=start_date.isoformat() if start_date else None,
        end_date=end_date.isoformat() if end_date else None,
        province=province,
        city=city,
        gender=gender,
        occupation=occupation,
        education=education,
        age_group=age_group,
        session=session,
        respondent_id=respondent_id
    )


# ============================================================
# ANALYTICS — LEGACY / CP4
# ============================================================

@app.get('/api/analytics')
def get_analytics(
    kind: str = Depends(authorize_source),
    q: dict = Depends(query_args),
    include_respondents: bool = False,
    db: Session = Depends(get_db)
):
    if kind != 'actual':
        return analytics(db, q)

    snapshot = actual_snapshot(db)

    # Memakai fungsi statistik A1, tanpa menghitung ulang EDA.
    result = analytics_notebook(
        snapshot,
        q,
        include_respondents=include_respondents
    )

    result = {
        **result,
        'source_kind': 'actual',
        'metadata': safe_snapshot_metadata(
            snapshot.metadata
        )
    }

    if not snapshot.available:
        result.update(
            unavailable_snapshot(snapshot)
        )

    return json_safe(result)


# ============================================================
# QUALITY — LEGACY / CP4
# ============================================================

@app.get('/api/quality')
def get_quality(
    kind: str = Depends(authorize_source),
    db: Session = Depends(get_db)
):
    if kind == 'actual':
        snapshot = actual_snapshot(db)

        if not snapshot.available:
            return {
                **unavailable_snapshot(snapshot),
                'quality': None
            }

        result = analytics_notebook(snapshot)

        return json_safe({
            'contract_version': result['contract_version'],
            'source_kind': 'actual',
            'available': True,
            'metadata': safe_snapshot_metadata(
                snapshot.metadata
            ),
            'quality': result['quality']
        })

    state = db.get(SourceState, 1)

    return {
        'source_kind': state.source_kind if state else 'empty',
        'quality': (
            json.loads(state.quality_json or '{}')
            if state else {}
        )
    }


# ============================================================
# DATA READINESS — LEGACY / CP4
# ============================================================

@app.get('/api/data-readiness')
def get_data_readiness(
    request: Request,
    kind: str = Depends(authorize_source),
    db: Session = Depends(get_db)
):
    if kind == 'actual':
        snapshot = actual_snapshot(db)

        result = build_h7_readiness(
            snapshot,
            configured_release(request)
        )

        return json_safe({
            **result,
            'label': 'DATA AKTUAL',
            'access_restricted': False
        })

    from .bp_policy import assessed_frame

    state = db.get(SourceState, 1)

    source_kind = state.source_kind if state else 'empty'

    quality = (
        json.loads(state.quality_json or '{}')
        if state else {}
    )

    profiles, sessions, daily = frames(db)

    if len(sessions):
        sessions = assessed_frame(sessions)

    result = build_readiness(
        profiles,
        sessions,
        daily,
        quality,
        source_kind
    )

    result['access_restricted'] = False

    return result


# ============================================================
# CP4 — PREDICTION H+7
# ============================================================

@app.get('/api/model/predict-h7')
def get_prediction_h7(
    request: Request,
    kind: str = Depends(authorize_source),
    respondent_id: str = Query(
        ...,
        min_length=1,
        max_length=40
    ),
    origin_date: str | None = Query(
        None,
        pattern=r'^\d{4}-\d{2}-\d{2}$'
    ),
    db: Session = Depends(get_db)
):
    if kind != 'actual':
        return prediction_error(
            ['SOURCE_NOT_ACTUAL']
        )

    result = predict_h7_response(
        actual_snapshot(db),
        respondent_id,
        origin_date,
        configured_release(request)
    )

    if isinstance(result, JSONResponse):
        return result

    return json_safe(result)


# ============================================================
# CP4 — MODEL EVALUATION
# ============================================================

@app.get('/api/model/evaluation-h7')
def get_evaluation_h7(
    request: Request,
    kind: str = Depends(authorize_source),
    db: Session = Depends(get_db)
):
    if kind != 'actual':
        snapshot = NotebookSnapshot(
            False,
            kind,
            'SOURCE_NOT_ACTUAL'
        )

        return json_safe(
            evaluation_h7_response(snapshot, None)
        )

    return json_safe(
        evaluation_h7_response(
            actual_snapshot(db),
            configured_release(request)
        )
    )


# ============================================================
# LEGACY — BASELINE MODEL
# ============================================================

@app.get('/api/model/baseline')
def baseline_metadata(
    kind: str = Depends(authorize_source),
    db: Session = Depends(get_db)
):
    from .baseline import load_experiment

    if kind != 'synthetic':
        return dict(
            available=False,
            message=(
                'Baseline eksperimen hanya tersedia '
                'pada DATA SINTETIS / SIMULASI.'
            )
        )

    state = db.get(SourceState, 1)

    result = load_experiment(
        active_model_dir()
    )

    if result['available']:
        batch = json.loads(
            state.quality_json or '{}'
        ).get('prepared_content_sha256')

        result['warehouse_batch_match'] = (
            batch == result['provenance']['prepared_content_sha256']
            if batch else None
        )

        result['warehouse_match_note'] = (
            'Kecocokan berdasarkan fingerprint batch ETL, '
            'bukan evaluasi ulang model pada filter aktif.'
        )

    return result


@app.get(
    '/api/model/predict-baseline',
    dependencies=[Depends(require_demo_source)]
)
def predict_baseline(
    respondent_id: str = Query(
        ...,
        min_length=1,
        max_length=40
    ),
    asof_date: date | None = None,
    db: Session = Depends(get_db)
):
    from .baseline import predict_naive, load_experiment

    state = db.get(SourceState, 1)

    if not state or state.source_kind != 'synthetic':
        raise HTTPException(
            409,
            'Baseline demo hanya tersedia pada dataset sintetis.'
        )

    experiment = load_experiment(
        active_model_dir()
    )

    if not experiment['available']:
        raise HTTPException(
            409,
            experiment['message']
        )

    _, sessions, _ = frames(db)

    try:
        result = predict_naive(
            sessions,
            respondent_id,
            asof_date
        )

    except LookupError as exc:
        raise HTTPException(404, str(exc))

    except ValueError as exc:
        raise HTTPException(422, str(exc))

    return {
        **result,
        'artifact_run_id': experiment['run_id'],
        'target_approved': False
    }


# ============================================================
# LEGACY — MODEL COMPARISON
# ============================================================

@app.get('/api/model/comparison')
def model_comparison(
    kind: str = Depends(authorize_source),
    db: Session = Depends(get_db)
):
    from . import model_service as ms

    if kind != 'synthetic':
        return dict(
            available=False,
            message=(
                'Perbandingan model hanya tersedia '
                'pada DATA SINTETIS / SIMULASI.'
            )
        )

    state = db.get(SourceState, 1)

    try:
        return ms.load_serving_metadata(
            active_model_dir()
            / 'experiments',
            source_kind=state.source_kind,
            data_version=model_batch_version(state)
        )

    except ms.ModelUnavailable as exc:
        return dict(
            available=False,
            message=str(exc),
            error_code=exc.error_code
        )


def model_batch_version(state):
    from .model_service import ModelUnavailable

    try:
        quality = json.loads(
            state.quality_json or '{}'
        )

        if not isinstance(quality, dict):
            raise ValueError('not an object')

        return quality.get('prepared_content_sha256')

    except (ValueError, TypeError) as exc:
        raise ModelUnavailable(
            'Metadata batch warehouse tidak valid.',
            'DATASET_METADATA_INVALID'
        ) from exc


# ============================================================
# LEGACY — MODEL PREDICTION
# ============================================================

@app.get(
    '/api/model/predict',
    dependencies=[Depends(require_demo_source)]
)
def predict_model(
    respondent_id: str = Query(
        ...,
        min_length=1,
        max_length=40
    ),
    asof_date: date | None = None,
    db: Session = Depends(get_db)
):
    """Prediksi rerata SBP tujuh hari untuk demo sintetis."""

    from . import model_service as ms

    state = db.get(SourceState, 1)

    if not state or state.source_kind != 'synthetic':
        raise HTTPException(
            409,
            'Prediksi model hanya tersedia pada dataset sintetis.'
        )

    try:
        model, info = ms.load_serving_model(
            active_model_dir()
            / 'experiments',
            source_kind=state.source_kind,
            data_version=model_batch_version(state)
        )

    except ms.ModelUnavailable as exc:
        return JSONResponse(
            status_code=409,
            content={
                'detail': str(exc),
                'error_code': exc.error_code
            }
        )

    profiles, sessions, days = frames(db)

    try:
        return ms.predict(
            model,
            info,
            profiles,
            days,
            sessions,
            respondent_id,
            asof_date
        )

    except ms.UnknownRespondent as exc:
        raise HTTPException(404, str(exc))

    except ms.InsufficientHistory as exc:
        raise HTTPException(422, str(exc))

    except ms.ModelFailure as exc:
        raise HTTPException(503, str(exc))


# ============================================================
# CP4 — MINIMAL ACTUAL EXPORT
# ============================================================

ACTUAL_EXPORT_FIELDS = {
    'participants': [
        'respondent_id',
        'age_group'
    ],

    'daily': [
        'respondent_id',
        'date',
        'sleep_minutes',
        'activity_total_minutes',
        'caffeine_total_ml',
        'quality_status',
        'flag_needs_review'
    ],

    'sessions': [
        'respondent_id',
        'date',
        'session',
        'sbp1',
        'dbp1',
        'sbp2',
        'dbp2'
    ]
}


def actual_export_frame(snapshot, export_kind, query):
    """Proyeksi minimal data aktual yang telah diotorisasi.

    Filter profil dan tanggal mengikuti cakupan analitik CP4.
    Filter sesi hanya diterapkan pada ekspor sesi.
    """

    profiles = snapshot.profiles.copy()
    daily = snapshot.daily.copy()
    sessions = snapshot.sessions.copy()

    profiles['age_group'] = profiles['age'].map(
        age_band
    )

    for field in (
        'gender',
        'province',
        'city',
        'occupation',
        'education',
        'respondent_id',
        'age_group'
    ):
        if query.get(field):
            profiles = profiles.loc[
                profiles[field].eq(query[field])
            ]

    allowed_ids = set(
        profiles['respondent_id']
    )

    daily = daily.loc[
        daily['respondent_id'].isin(allowed_ids)
    ]

    daily['date'] = pd.to_datetime(
        daily['date']
    ).dt.normalize()

    if query.get('start_date'):
        daily = daily.loc[
            daily['date'].ge(
                pd.Timestamp(query['start_date'])
            )
        ]

    if query.get('end_date'):
        daily = daily.loc[
            daily['date'].le(
                pd.Timestamp(query['end_date'])
            )
        ]

    if export_kind == 'participants':
        return profiles.loc[
            profiles['respondent_id'].isin(
                daily['respondent_id']
            ),
            ACTUAL_EXPORT_FIELDS['participants']
        ].copy()

    if export_kind == 'daily':
        result = daily[
            ACTUAL_EXPORT_FIELDS['daily']
        ].copy()

    else:
        sessions['date'] = pd.to_datetime(
            sessions['date']
        ).dt.normalize()

        allowed_days = daily[
            ['respondent_id', 'date']
        ].drop_duplicates()

        sessions = sessions.merge(
            allowed_days,
            on=['respondent_id', 'date'],
            how='inner',
            validate='many_to_one'
        )

        if query.get('session'):
            sessions = sessions.loc[
                sessions['session'].eq(
                    query['session']
                )
            ]

        result = sessions[
            ACTUAL_EXPORT_FIELDS['sessions']
        ].copy()

    result['date'] = result['date'].dt.strftime(
        '%Y-%m-%d'
    )

    return result


# ============================================================
# CSV SERIALIZATION
# ============================================================

def csv_response(df, export_kind, source_kind):
    """Melindungi CSV dari spreadsheet formula injection."""

    def safe_csv(value):
        if isinstance(value, str):
            if value.lstrip().startswith(
                ('=', '+', '-', '@')
            ):
                return "'" + value

            if value.startswith(('\t', '\r', '\n')):
                return "'" + value

        return value

    df = df.copy()

    for column in df.columns:
        df[column] = df[column].map(safe_csv)

    content = df.to_csv(
        index=False
    ).encode('utf-8-sig')

    filename = (
        f'toba_actual_{export_kind}.csv'
        if source_kind == 'actual'
        else f'toba_{export_kind}.csv'
    )

    return StreamingResponse(
        BytesIO(content),
        media_type='text/csv',
        headers={
            'Content-Disposition': (
                f'attachment; filename={filename}'
            )
        }
    )


# ============================================================
# EXPORT — LEGACY / CP4
# ============================================================

@app.get('/api/data/export/{kind}')
def export(
    kind: Literal['sessions', 'daily', 'participants'],
    source_kind: str = Depends(authorize_source),
    q: dict = Depends(query_args),
    db: Session = Depends(get_db)
):
    if source_kind == 'actual':
        snapshot = actual_snapshot(db)

        if not snapshot.available:
            reason = snapshot_reason(snapshot)

            return JSONResponse(
                status_code=409,
                content={
                    'detail': ERROR_MESSAGES[reason],
                    'error_code': reason,
                    'available': False
                }
            )

        df = actual_export_frame(
            snapshot,
            kind,
            q
        )

        return csv_response(
            df, kind, source_kind
        )

    result = analytics(db, q)

    if kind == 'sessions':
        rows = result['session_rows']

    elif kind == 'daily':
        rows = result['daily_rows']

    else:
        rows = result['participants']

    df = pd.DataFrame(
        rows,
        columns=EXPORT_FIELDS[kind]
    )

    return csv_response(
        df, kind, source_kind
    )

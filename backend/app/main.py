"""Toba Health Insight API — CP4 Security and Data Access."""

from contextlib import asynccontextmanager
from datetime import date
from io import BytesIO
import json
import os
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import FastAPI, Depends, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, exists
from sqlalchemy.exc import SQLAlchemyError

from .db import Base, engine, SessionLocal, get_db
from .models import SourceState, Participant, DailyBehavior, BPSession
from . import security
from .analytics_v2 import (
    analytics,
    frames,
    metadata_payload,
    EXPORT_FIELDS,
    AGE_GROUPS
)


# ============================================================
# APPLICATION CONFIGURATION
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    security.validate_runtime_config()

    # Membuat tabel yang belum tersedia.
    # ETL dan seed tidak dijalankan oleh web server.
    Base.metadata.create_all(bind=engine)

    yield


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


# ============================================================
# ERROR HANDLING
# ============================================================

@app.exception_handler(SQLAlchemyError)
async def database_unavailable(request, exc):
    return JSONResponse(
        status_code=503,
        content={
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


# ============================================================
# SOURCE AUTHORIZATION CP4
# ============================================================

def authorize_source(
    request: Request,
    db: Session = Depends(get_db)
):
    """Memeriksa jenis sumber sebelum mengakses data responden."""

    kind = db.scalar(
        select(SourceState.source_kind)
        .where(SourceState.id == 1)
    )

    # Warehouse tanpa identitas sumber tidak boleh dianggap
    # sebagai demo apabila masih berisi data.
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

        return 'empty'

    # Data aktual wajib melewati autentikasi dan otorisasi.
    if kind == 'actual':
        security.require_actual_access(request)
        return kind

    # Sumber tidak dikenal ditolak.
    if kind != 'synthetic':
        raise security.access_denied()

    return kind


def require_demo_source(
    kind: str = Depends(authorize_source)
):
    """Mencegah endpoint legacy membuka data aktual sebelum A3.3."""

    if kind == 'actual':
        raise security.AccessError(
            status_code=409,
            error_code='CP4_INTEGRATION_PENDING',
            detail='Layanan aktual CP4 belum tersedia.'
        )

    return kind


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
# METADATA
# ============================================================

@app.get(
    '/api/meta',
    dependencies=[Depends(require_demo_source)]
)
def metadata(db: Session = Depends(get_db)):
    return metadata_payload(db)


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
    respondent_id: str | None = Query(None, max_length=40)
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
# ANALYTICS
# ============================================================

@app.get(
    '/api/analytics',
    dependencies=[Depends(require_demo_source)]
)
def get_analytics(
    q: dict = Depends(query_args),
    db: Session = Depends(get_db)
):
    return analytics(db, q)


# ============================================================
# DATA QUALITY
# ============================================================

@app.get(
    '/api/quality',
    dependencies=[Depends(require_demo_source)]
)
def get_quality(db: Session = Depends(get_db)):
    state = db.get(SourceState, 1)

    return {
        'source_kind': state.source_kind if state else 'empty',
        'quality': (
            json.loads(state.quality_json or '{}')
            if state else {}
        )
    }


# ============================================================
# DATA READINESS
# ============================================================

@app.get(
    '/api/data-readiness',
    dependencies=[Depends(require_demo_source)]
)
def get_data_readiness(db: Session = Depends(get_db)):
    """Ringkasan kesiapan data dan ML untuk jalur demo."""

    from .data_readiness import build_readiness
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

    # Hanya sumber sintetis atau kosong yang dapat mencapai
    # handler legacy ini.
    result['access_restricted'] = False

    return result


# ============================================================
# BASELINE MODEL — SYNTHETIC DEMO
# ============================================================

@app.get(
    '/api/model/baseline',
    dependencies=[Depends(authorize_source)]
)
def baseline_metadata(db: Session = Depends(get_db)):
    from .baseline import load_experiment

    state = db.get(SourceState, 1)

    if not state or state.source_kind != 'synthetic':
        return dict(
            available=False,
            message=(
                'Baseline eksperimen hanya tersedia '
                'pada DATA SINTETIS / SIMULASI.'
            )
        )

    result = load_experiment(
        Path(os.getenv('MODEL_DIR', '/app/models'))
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
        Path(os.getenv('MODEL_DIR', '/app/models'))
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
# MODEL COMPARISON — SYNTHETIC DEMO
# ============================================================

@app.get(
    '/api/model/comparison',
    dependencies=[Depends(authorize_source)]
)
def model_comparison(db: Session = Depends(get_db)):
    """Perbandingan algoritma dari artefak model sintetis."""

    from . import model_service as ms

    state = db.get(SourceState, 1)

    if not state or state.source_kind != 'synthetic':
        return dict(
            available=False,
            message=(
                'Perbandingan model hanya tersedia '
                'pada DATA SINTETIS / SIMULASI.'
            )
        )

    try:
        return ms.load_serving_metadata(
            Path(os.getenv('MODEL_DIR', '/app/models'))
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
    """Memeriksa fingerprint dataset model legacy."""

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
# MODEL PREDICTION — SYNTHETIC DEMO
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
    """Prediksi rerata SBP tujuh hari untuk model sintetis lama.

    Bukan model penelitian aktual H+7 dan bukan diagnosis.
    """

    from . import model_service as ms

    state = db.get(SourceState, 1)

    if not state or state.source_kind != 'synthetic':
        raise HTTPException(
            409,
            'Prediksi model hanya tersedia pada dataset sintetis.'
        )

    try:
        model, info = ms.load_serving_model(
            Path(os.getenv('MODEL_DIR', '/app/models'))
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
# DATA EXPORT
# ============================================================

@app.get(
    '/api/data/export/{kind}',
    dependencies=[Depends(require_demo_source)]
)
def export(
    kind: Literal['sessions', 'daily', 'participants'],
    q: dict = Depends(query_args),
    db: Session = Depends(get_db)
):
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

    # Perlindungan spreadsheet formula injection.
    def safe_csv(value):
        if isinstance(value, str):
            if value.lstrip().startswith(
                ('=', '+', '-', '@')
            ):
                return "'" + value

            if value.startswith(('\t', '\r', '\n')):
                return "'" + value

        return value

    for column in df.columns:
        df[column] = df[column].map(safe_csv)

    content = df.to_csv(
        index=False
    ).encode('utf-8-sig')

    return StreamingResponse(
        BytesIO(content),
        media_type='text/csv',
        headers={
            'Content-Disposition': (
                f'attachment; filename=toba_{kind}.csv'
            )
        }
    )

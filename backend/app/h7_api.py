
"""Adapter HTTP untuk layanan model H+7 CP4."""

import logging
import os

from datetime import date
from pathlib import Path

from fastapi.responses import JSONResponse

from . import security

from .h7_registry import (
    H7Release,
    H7ReleaseError,
    load_h7_release
)

from .notebook_read import NotebookSnapshot

from .prediction_h7 import (
    CONTRACT_VERSION,
    predict_h7,
    evaluation_h7
)


logger = logging.getLogger(__name__)


# ============================================================
# KONFIGURASI RELEASE MODEL
# ============================================================

def load_configured_release() -> H7Release | None:
    """Memuat satu release privat yang disetujui operator."""

    if not security.actual_view_allowed():
        return None

    run_dir = os.getenv('H7_RUN_DIR', '').strip()
    trusted_root = os.getenv('H7_TRUSTED_ROOT', '').strip()
    manifest_sha256 = os.getenv('H7_MANIFEST_SHA256', '').strip()

    if not any((run_dir, trusted_root, manifest_sha256)):
        return None

    if not all((run_dir, trusted_root, manifest_sha256)):
        logger.warning('Konfigurasi release H+7 belum lengkap.')
        return None

    if not (
        Path(run_dir).is_absolute()
        and Path(trusted_root).is_absolute()
    ):
        logger.warning('Konfigurasi direktori H+7 tidak valid.')
        return None

    try:
        return load_h7_release(
            Path(run_dir),
            trusted_root=Path(trusted_root),
            expected_manifest_sha256=manifest_sha256
        )

    except H7ReleaseError:
        logger.warning('Release H+7 gagal melewati verifikasi.')
        return None

    except Exception:
        logger.error('Layanan release H+7 tidak dapat dimuat.')
        return None


# ============================================================
# PEMETAAN ERROR KE HTTP
# ============================================================

ERROR_STATUS = {
    'SOURCE_NOT_ACTUAL': 409,
    'PROVENANCE_UNAVAILABLE': 409,
    'INVALID_SNAPSHOT': 409,
    'MODEL_UNAVAILABLE': 409,
    'BATCH_MISMATCH': 409,
    'ORIGIN_BEFORE_MODEL_CUTOFF': 409,
    'ORIGIN_NOT_VERIFIED': 409,

    'UNKNOWN_RESPONDENT': 404,

    'INVALID_INPUT': 422,
    'UNKNOWN_TO_MODEL': 422,
    'HISTORY_GAP': 422,
    'TIMESTAMP_CONFLICT': 422,
    'LATE_SUBMISSION': 422,
    'INVALID_HISTORY_BP': 422,

    'MODEL_PREDICTION_FAILED': 503,
    'INVALID_MODEL_OUTPUT': 503,
    'SERVICE_UNAVAILABLE': 503
}


ERROR_MESSAGES = {
    'SOURCE_NOT_ACTUAL':
        'Layanan H+7 membutuhkan sumber data aktual.',

    'PROVENANCE_UNAVAILABLE':
        'Identitas dan provenance batch belum tersedia.',

    'INVALID_SNAPSHOT':
        'Snapshot data belum memenuhi kontrak CP4.',

    'MODEL_UNAVAILABLE':
        'Release model H+7 belum tersedia.',

    'BATCH_MISMATCH':
        'Batch data tidak sesuai dengan release model.',

    'ORIGIN_BEFORE_MODEL_CUTOFF':
        'Tanggal origin berada sebelum cutoff model.',

    'ORIGIN_NOT_VERIFIED':
        'Tanggal origin belum didukung release model.',

    'UNKNOWN_RESPONDENT':
        'Responden tidak ditemukan.',

    'INVALID_INPUT':
        'Parameter prediksi tidak valid.',

    'UNKNOWN_TO_MODEL':
        'Responden belum memenuhi cakupan model.',

    'HISTORY_GAP':
        'Histori tiga hari berturut-turut belum lengkap.',

    'TIMESTAMP_CONFLICT':
        'Terdapat konflik waktu pada histori pengamatan.',

    'LATE_SUBMISSION':
        'Histori tersedia setelah batas cutoff.',

    'INVALID_HISTORY_BP':
        'Pembacaan tekanan darah dalam histori tidak valid.',

    'MODEL_PREDICTION_FAILED':
        'Model tidak dapat menghasilkan prediksi.',

    'INVALID_MODEL_OUTPUT':
        'Keluaran model tidak memenuhi pemeriksaan validitas.',

    'SERVICE_UNAVAILABLE':
        'Layanan model H+7 tidak dapat digunakan.'
}


def prediction_error(reason_codes, *, eligible=False):
    """Respons gagal tanpa identitas atau data kesehatan."""

    allowed_codes = [
        code
        for code in (reason_codes or [])
        if code in ERROR_STATUS
    ]

    code = (
        allowed_codes[0]
        if allowed_codes
        else 'SERVICE_UNAVAILABLE'
    )

    return JSONResponse(
        status_code=ERROR_STATUS[code],
        content={
            'contract_version': CONTRACT_VERSION,
            'detail': ERROR_MESSAGES[code],
            'error_code': code,
            'reason_codes': allowed_codes or [code],
            'available': False,
            'eligible': eligible is True,
            'prediction': None,
            'category': None
        }
    )


# ============================================================
# ADAPTER PREDIKSI H+7
# ============================================================

def predict_h7_response(
    snapshot: NotebookSnapshot,
    respondent_id: str,
    origin_date: date | str | None,
    release: H7Release | None
):
    """Memanggil layanan prediksi H+7 yang sudah diotorisasi."""

    if snapshot.source_kind != 'actual':
        return prediction_error(['SOURCE_NOT_ACTUAL'])

    if (
        not isinstance(respondent_id, str)
        or not respondent_id.strip()
        or len(respondent_id) > 40
    ):
        return prediction_error(['INVALID_INPUT'])

    result = predict_h7(
        snapshot,
        respondent_id,
        origin_date,
        release
    )

    if not result.get('available') or not result.get('eligible'):
        return prediction_error(
            result.get('reason_codes', []),
            eligible=result.get('eligible') is True
        )

    if (
        result.get('prediction') is None
        or result.get('category') is None
    ):
        return prediction_error(
            ['INVALID_MODEL_OUTPUT'],
            eligible=result.get('eligible') is True
        )

    allowed_fields = (
        'contract_version',
        'source_kind',
        'available',
        'eligible',
        'respondent_id',
        'origin_date',
        'cutoff',
        'target_date',
        'history_days',
        'horizon_days',
        'unit',
        'prediction',
        'category',
        'history_daily',
        'last_observed',
        'actual_at_target',
        'actual_at_target_status',
        'predicted_change_from_origin',
        'actual_error',
        'prediction_semantics',
        'model_name',
        'model_run_id',
        'source_run_id',
        'data_version',
        'reason_codes'
    )

    response = {
        field: result[field]
        for field in allowed_fields
        if field in result
    }

    response['message'] = (
        'Kategori referensi penelitian. Bukan diagnosis medis.'
    )

    return response


# ============================================================
# ADAPTER EVALUASI MODEL H+7
# ============================================================

def evaluation_h7_response(
    snapshot: NotebookSnapshot,
    release: H7Release | None
):
    """Mengembalikan evaluasi agregat dari release terverifikasi."""

    if snapshot.source_kind != 'actual':
        release = None

    result = evaluation_h7(snapshot, release)

    allowed_fields = (
        'contract_version',
        'available',
        'run_id',
        'source_run_id',
        'forecast_cutoff',
        'unit',
        'validation_ranking',
        'validation_groups',
        'test_summary',
        'test_per_target',
        'coverage',
        'category_summary',
        'category_confusion',
        'limitations',
        'reason_codes',
        'best_ml_validation',
        'best_overall_validation',
        'metric_definition'
    )

    response = {
        field: result[field]
        for field in allowed_fields
        if field in result
    }

    response['source_kind'] = snapshot.source_kind

    if not result.get('available'):
        reason_codes = [
            code
            for code in result.get('reason_codes', [])
            if code in ERROR_STATUS
        ]

        response['reason_codes'] = (
            reason_codes or ['SERVICE_UNAVAILABLE']
        )

        response['message'] = ERROR_MESSAGES[
            response['reason_codes'][0]
        ]

    return response

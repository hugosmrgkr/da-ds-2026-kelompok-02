"""Verify a configured private H+7 notebook batch, optionally against local API.

Does not load joblib, modify files, print identifiers/readings, or write to the
warehouse. Technical parity does not establish original-source authenticity.
Use only trusted local artifacts, with the local H+7 stack in LocalAccess mode
for --api. Assumption-adjusted batches belong to a separate test environment.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
import re
import sys
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from etl.notebook_dataset import read_batch
from scripts.configure_local_h7 import read_env

TARGETS = ('morning_sbp_avg', 'morning_dbp_avg', 'evening_sbp_avg', 'evening_dbp_avg')


class VerificationError(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise VerificationError(code)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def validate_files(root=ROOT):
    root = Path(root).resolve()
    private = (root / 'data/private').resolve()
    work = (private / 'notebook_work').resolve()
    require(work.is_relative_to(private), 'PRIVATE_PATH')
    env = read_env(root / '.env')
    require(bool(env.get('CP4_H7_PRIVATE_RUN_DIR')), 'MODEL_CONFIGURATION_MISSING')
    run = (root / env['CP4_H7_PRIVATE_RUN_DIR']).resolve(strict=True)
    require(run.is_relative_to(private), 'MODEL_NOT_PRIVATE')
    approved = env.get('CP4_H7_MANIFEST_HASH', '')
    require(bool(re.fullmatch('[0-9a-f]{64}', approved)), 'MANIFEST_HASH_MISSING')
    require(digest(run / 'status_modeling.json') == approved, 'MANIFEST_HASH')
    manifest = json.loads((run / 'status_modeling.json').read_text(encoding='utf-8-sig'))
    batch = read_batch(work)
    require(manifest['status'] == 'COMPLETED' and manifest['history'] == 3 and manifest['horizon'] == 7, 'MODEL_CONTRACT')
    require(manifest['source_run_id'] == batch.run_id, 'MODEL_BATCH')
    for field, filename in [('input_sha256', 'hasil_preprocessing_final.csv'), ('profile_sha256', 'form_awal.csv'), ('quality_sha256', 'laporan_kualitas_per_baris.csv')]:
        require(manifest[field] == batch.hashes[filename], 'MODEL_SOURCE_HASH')
    require(manifest.get('source_verified_independently') is batch.source_verified_independently, 'SOURCE_PROVENANCE')
    if (work / 'catatan_harian.csv').is_file():
        status = json.loads((work / 'status_data_preparation.json').read_text(encoding='utf-8-sig'))
        require(digest(work / 'catatan_harian.csv') == status['raw_sha256'], 'RAW_HASH')
    files = manifest['files']
    require(isinstance(files, dict) and bool(files), 'ARTIFACT_LIST')
    require('PRIVAT/model_h7.joblib' in {n.replace('\\', '/') for n in files}, 'MODEL_FILE_NOT_MANIFESTED')
    require('PRIVAT/hasil_prediksi_h7.csv' in {n.replace('\\', '/') for n in files}, 'FORECAST_NOT_MANIFESTED')
    for name, expected in files.items():
        path = (run / name.replace('\\', '/')).resolve(strict=True)
        require(path.is_relative_to(run) and path.is_file() and digest(path) == expected, 'ARTIFACT_HASH')
    with (run / 'PRIVAT/hasil_prediksi_h7.csv').open(encoding='utf-8-sig', newline='') as handle:
        forecast = list(csv.DictReader(handle))
    ids = {row['respondent_id'] for row in forecast}
    require(len(ids) == len(forecast) == manifest['forecast_eligible'], 'FORECAST_COUNT')
    require(ids.issubset(batch.profiles) and len(ids) <= manifest['forecast_total'] <= len(batch.profiles), 'FORECAST_COVERAGE')
    cutoff = datetime.fromisoformat(manifest['forecast_cutoff']).date()
    origin = cutoff - timedelta(days=1)
    target = origin + timedelta(days=7)
    for row in forecast:
        require(date.fromisoformat(row['origin_date']) == origin and date.fromisoformat(row['target_date']) == target, 'FORECAST_DATE')
        values = [float(row['pilihan_' + key]) for key in TARGETS]
        require(all(isfinite(v) and v > 0 for v in values) and values[0] > values[1] and values[2] > values[3], 'FORECAST_VALUES')
    return batch, manifest, forecast


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def loopback_fetch(port):
    opener = build_opener(ProxyHandler({}), NoRedirect())

    def fetch(path):
        with opener.open(f'http://127.0.0.1:{port}' + path, timeout=60) as response:
            return json.load(response)

    return fetch


def validate_api(batch, manifest, forecast, fetch):
    meta = fetch('/api/meta')
    require(meta.get('notebook_run_id') == batch.run_id and meta.get('data_version') == batch.hashes['hasil_preprocessing_final.csv'], 'API_BATCH')
    require(meta.get('participants') == len(batch.profiles) and meta.get('daily_records') == len(batch.days), 'API_COUNTS')
    require(meta.get('session_records') == batch.quality_summary['total_bp_sessions'], 'API_SESSION_COUNTS')
    require(meta.get('source_verified_independently') is batch.source_verified_independently, 'API_PROVENANCE')
    eligible = meta.get('prediction_eligibility') or {}
    require(eligible.get('eligible_count') == len(forecast) and eligible.get('total_respondents') == len(batch.profiles), 'API_COVERAGE')
    require(set(eligible.get('eligible_ids', [])) == {row['respondent_id'] for row in forecast}, 'API_ELIGIBLE_IDS')
    evaluation = fetch('/api/model/evaluation-h7')
    require(evaluation.get('available') is True and evaluation.get('run_id') == manifest['run_id'] and evaluation.get('source_run_id') == batch.run_id, 'API_MODEL')
    for row in forecast:
        result = fetch('/api/model/predict-h7?' + urlencode({'respondent_id': row['respondent_id']}))
        require(result.get('available') is True and result.get('eligible') is True and result.get('model_run_id') == manifest['run_id'] and result.get('source_run_id') == batch.run_id and result.get('data_version') == batch.hashes['hasil_preprocessing_final.csv'] and result.get('origin_date') == row['origin_date'] and result.get('target_date') == row['target_date'], 'API_PREDICTION_CONTRACT')
        predicted = result.get('prediction') or {}
        for key in TARGETS:
            require(isclose(float(predicted[key]), float(row['pilihan_' + key]), rel_tol=0, abs_tol=1e-6), 'API_NOTEBOOK_PARITY')
    if not forecast:
        print('API OK: metadata/model cocok; tidak ada prediksi layak untuk diuji.')
    else:
        print(f'API OK: {len(forecast)} prediksi, {len(forecast) * len(TARGETS)} nilai cocok (toleransi 1e-6 mmHg).')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', action='store_true', help='Verifikasi API loopback dalam mode LocalAccess')
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error('Port harus berada pada 1024..65535.')
    try:
        batch, manifest, forecast = validate_files()
        print(f'BATCH OK: {len(batch.days)} catatan, {len(batch.profiles)} profil, {len(manifest["files"])} artefak.')
        if not batch.source_verified_independently:
            print('PERINGATAN: sumber belum diverifikasi independen; data dengan timestamp asumsi hanya untuk uji teknis.')
        if args.api:
            validate_api(batch, manifest, forecast, loopback_fetch(args.port))
    except Exception as exc:
        code = str(exc) if isinstance(exc, VerificationError) else type(exc).__name__
        print('VERIFIKASI GAGAL: ' + code, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

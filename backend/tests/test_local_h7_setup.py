"""Local setup must bind the supplied batch without replacing existing credentials."""
from hashlib import sha256
import json
from pathlib import Path
import shutil

import pytest

from backend.tests.test_notebook_etl import batch_folder  # noqa: F401
from etl.notebook_dataset import read_batch
from scripts.configure_local_h7 import configure, read_env


@pytest.fixture
def local_package(tmp_path, batch_folder):
    root = tmp_path / 'install'
    batch = root / 'data/private/notebook_work'
    shutil.copytree(batch_folder, batch)
    source = read_batch(batch)
    run = batch / 'hasil_modeling_h7/run_fixture'
    (run / 'PRIVAT').mkdir(parents=True)
    (run / 'PRIVAT/model_h7.joblib').write_bytes(b'not-loaded-by-configurator')
    manifest = {'status': 'COMPLETED', 'history': 3, 'horizon': 7, 'source_run_id': source.run_id}
    for key, filename in [('input_sha256', 'hasil_preprocessing_final.csv'),
                          ('profile_sha256', 'form_awal.csv'),
                          ('quality_sha256', 'laporan_kualitas_per_baris.csv')]:
        manifest[key] = sha256((batch / filename).read_bytes()).hexdigest()
    (run / 'status_modeling.json').write_text(json.dumps(manifest), encoding='utf-8')
    (root / '.env.example').write_text('POSTGRES_PASSWORD=change-me-local-only\nCP4_H7_VIEWER_HASH=\nCP4_H7_ADMIN_HASH=\n', encoding='utf-8')
    return root, run


def test_first_setup_generates_local_tokens_and_is_idempotent(local_package):
    root, run = local_package
    result = configure(root)
    assert result['token_file_created'] and not result['existing_tokens_preserved']
    env = read_env(root / '.env')
    tokens = read_env(root / 'data/private/access_tokens.txt')
    assert env['CP4_H7_ADMIN_HASH'] != env['CP4_H7_VIEWER_HASH']
    assert env['CP4_H7_MANIFEST_HASH'] == sha256((run / 'status_modeling.json').read_bytes()).hexdigest()
    assert env['CP4_H7_PRIVATE_RUN_DIR'].startswith('./data/private/')
    assert sha256(tokens['ADMIN_TOKEN'].encode()).hexdigest() == env['CP4_H7_ADMIN_HASH']
    assert all(token not in json.dumps(result) for token in tokens.values())
    env_bytes, token_bytes = (root / '.env').read_bytes(), (root / 'data/private/access_tokens.txt').read_bytes()
    assert configure(root)['existing_tokens_preserved']
    assert (root / '.env').read_bytes() == env_bytes
    assert (root / 'data/private/access_tokens.txt').read_bytes() == token_bytes


def test_existing_database_password_is_preserved(local_package):
    root, _ = local_package
    (root / '.env').write_text('POSTGRES_PASSWORD=existing-local-fixture-value\nWEB_PORT=8181\n', encoding='utf-8')
    configure(root)
    env = read_env(root / '.env')
    assert env['POSTGRES_PASSWORD'] == 'existing-local-fixture-value'
    assert env['WEB_PORT'] == '8181'


def test_existing_token_file_mismatch_does_not_report_success_or_overwrite(local_package):
    root, _ = local_package
    configure(root)
    token_file = root / 'data/private/access_tokens.txt'
    token_file.write_text('ADMIN_TOKEN=stale-fixture\nVIEWER_TOKEN=stale-fixture\n', encoding='utf-8')
    env_before = (root / '.env').read_bytes()
    tokens_before = token_file.read_bytes()
    with pytest.raises(ValueError, match='Token lokal dan hash'):
        configure(root)
    assert (root / '.env').read_bytes() == env_before
    assert token_file.read_bytes() == tokens_before


def test_batch_mismatch_leaves_environment_untouched(local_package):
    root, run = local_package
    manifest = json.loads((run / 'status_modeling.json').read_text())
    manifest['input_sha256'] = '0' * 64
    (run / 'status_modeling.json').write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(ValueError, match='Hash sumber'):
        configure(root)
    assert not (root / '.env').exists()
    assert not (root / 'data/private/access_tokens.txt').exists()


def test_multiple_runs_require_an_explicit_choice(local_package):
    root, run = local_package
    shutil.copytree(run, run.with_name('run_second'))
    with pytest.raises(ValueError, match='eksplisit'):
        configure(root)
    assert not (root / '.env').exists()
    assert configure(root, run)['status'] == 'CONFIGURED'

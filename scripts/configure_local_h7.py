"""Prepare local H+7 configuration from an already completed private notebook run.

Only metadata and source hashes are read. The model is verified by the H+7
server before loading. Existing database passwords and working access tokens
are retained. No credential value is printed.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def read_env(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    return {key.strip(): value.strip() for line in path.read_text(encoding='utf-8').splitlines()
            if line.strip() and not line.lstrip().startswith('#') and '=' in line
            for key, value in [line.split('=', 1)]}


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)
    try:
        path.chmod(0o600)
    except OSError:
        pass  # Windows permissions inherit from the user's local folder.


def configure(root: Path, run_dir: Path | None = None) -> dict:
    from etl.notebook_dataset import read_batch

    root = root.resolve()
    private = root / 'data/private'
    batch_dir = private / 'notebook_work'
    batch = read_batch(batch_dir)
    if run_dir is None:
        choices = sorted((batch_dir / 'hasil_modeling_h7').glob('run_*/status_modeling.json'))
        if len(choices) != 1:
            raise ValueError('Pilih satu folder run secara eksplisit dengan --run-dir; tidak memilih model otomatis dari beberapa run.')
        run_dir = choices[0].parent
    elif not run_dir.is_absolute():
        run_dir = root / run_dir
    run_dir = run_dir.resolve(strict=True)
    if not run_dir.is_relative_to(private.resolve()):
        raise ValueError('Folder run harus berada di data/private/ proyek ini.')
    raw = (run_dir / 'status_modeling.json').read_bytes()
    manifest = json.loads(raw.decode('utf-8-sig'))
    if (manifest.get('status') != 'COMPLETED' or manifest.get('horizon') != 7
            or manifest.get('history') != 3 or manifest.get('source_run_id') != batch.run_id):
        raise ValueError('Manifest model belum selesai atau tidak cocok dengan batch preprocessing.')
    for field, filename in [('input_sha256', 'hasil_preprocessing_final.csv'),
                            ('profile_sha256', 'form_awal.csv'),
                            ('quality_sha256', 'laporan_kualitas_per_baris.csv')]:
        if manifest.get(field) != sha256((batch_dir / filename).read_bytes()).hexdigest():
            raise ValueError('Hash sumber model tidak cocok dengan batch preprocessing.')
    if not (run_dir / 'PRIVAT/model_h7.joblib').is_file():
        raise ValueError('Artefak model H+7 tidak ditemukan pada folder run.')

    path = root / '.env'
    current = read_env(path)
    access_path = private / 'access_tokens.txt'
    existing_hashes = [current.get(f'CP4_H7_{role}_HASH', '') for role in ('VIEWER', 'ADMIN')]
    configured = all(re.fullmatch('[0-9a-f]{64}', value) for value in existing_hashes)
    if configured and existing_hashes[0] == existing_hashes[1]:
        raise ValueError('Hash akses viewer dan admin harus berbeda.')
    if configured and access_path.exists():
        saved_tokens = read_env(access_path)
        for role, expected in zip(('VIEWER', 'ADMIN'), existing_hashes):
            access_value = saved_tokens.get(f'{role}_TOKEN', '')
            if not access_value or not hmac.compare_digest(sha256(access_value.encode()).hexdigest(), expected):
                raise ValueError('Token lokal dan hash .env tidak cocok; konfigurasi tidak ditimpa.')
    changes = {
        'CP4_H7_PRIVATE_RUN_DIR': './' + run_dir.relative_to(root).as_posix(),
        'CP4_H7_MANIFEST_HASH': sha256(raw).hexdigest(),
        'CP4_H7_ALLOW_ACTUAL': 'true',
    }
    tokens = None
    if not configured:
        if any(existing_hashes) or access_path.exists():
            raise ValueError('Konfigurasi token parsial ditemukan; periksa .env dan access_tokens.txt sebelum menulis ulang.')
        tokens = {role: secrets.token_urlsafe(32) for role in ('VIEWER', 'ADMIN')}
        changes.update({f'CP4_H7_{role}_HASH': sha256(value.encode()).hexdigest() for role, value in tokens.items()})
    if not current.get('POSTGRES_PASSWORD'):
        changes['POSTGRES_PASSWORD'] = secrets.token_urlsafe(32)
    base = path.read_text(encoding='utf-8') if path.exists() else (root / '.env.example').read_text(encoding='utf-8')
    lines, seen = [], set()
    for line in base.splitlines():
        key = line.split('=', 1)[0].strip() if '=' in line and not line.lstrip().startswith('#') else None
        if key in changes:
            if key not in seen:
                lines.append(f'{key}={changes[key]}')
                seen.add(key)
        else:
            lines.append(line)
    lines.extend(f'{key}={value}' for key, value in changes.items() if key not in seen)
    if tokens is not None:
        _write_private(access_path, '# Token lokal. Jangan commit atau membagikan file ini.\n' +
                       '\n'.join(f'{role}_TOKEN={value}' for role, value in tokens.items()) + '\n')
    _write_private(path, '\n'.join(lines) + '\n')
    return {'status': 'CONFIGURED', 'existing_tokens_preserved': configured,
            'token_file_created': tokens is not None,
            'message': 'Konfigurasi H+7 siap. Token baru tersimpan di data/private/access_tokens.txt; gunakan ADMIN_TOKEN untuk login.'
            if tokens else 'Konfigurasi H+7 siap; gunakan token admin yang telah Anda miliki.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, help='Folder run di dalam data/private; otomatis jika hanya ada satu')
    args = parser.parse_args(argv)
    try:
        result = configure(ROOT, args.run_dir)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # Avoid printing source records or private paths from parsing exceptions.
        print('Konfigurasi belum ditulis: periksa empat input preprocessing, manifest/model lengkap, serta token pada .env.', file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

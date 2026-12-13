"""Build a source ZIP, excluding private research outputs and local runtime files."""
import argparse
import json
import os
from fnmatch import fnmatch
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
EXCLUDE_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".next", "dist", "build", "coverage", "htmlcov",
    ".idea", ".vscode", ".aws", ".codex", ".agents", ".ipynb_checkpoints",
    "actual", "private", "privat", "raw", "backups", "playwright-report",
    "test-results", "hasil_preprocessing", "hasil_modeling_h7", "grafik_eda_perbandingan",
}
PRIVATE_FILES = {
    "catatan_harian.csv", "form_awal.csv", "hasil_preprocessing_final.csv",
    "laporan_kualitas_per_baris.csv", "status_data_preparation.json",
    "aktual_vs_prediksi_test.csv", "dataset_fitur_target_h7.csv",
    "evaluasi_per_responden.csv", "hasil_prediksi_h7.csv", "kategori_aktual_harian.csv",
    "kategori_aktual_vs_prediksi_test.csv", "kelayakan_prediksi_per_responden.csv",
    "status_modeling.json",
}
PUBLIC_MODELS = {
    "models/linear_regression_synthetic.joblib",
    "models/experiments/linear_regression_synthetic.joblib",
    "models/releases/synthetic-protocol-v1/model.joblib",
    "models/tuning_week10/selected_model.joblib",
    "models/demo_cp4/linear_regression_synthetic.joblib",
    "models/demo_cp4/experiments/linear_regression_synthetic.joblib",
}
PRIVATE_SUFFIXES = (".pyc", ".pyo", ".pem", ".key", ".dump", ".dump.gz", ".dump.gpg",
                    ".sql", ".sql.gz", ".sql.gz.gpg", ".db", ".db-shm", ".db-wal",
                    ".sqlite", ".sqlite3", ".log", ".zip")


def include_file(relative):
    relative = Path(relative)
    name = relative.name.lower()
    if any(part.lower() in EXCLUDE_DIRS or part.startswith('pytest-cache-files-') for part in relative.parts):
        return False
    if name in PRIVATE_FILES or name == '.env' or (name.startswith('.env.') and name != '.env.example'):
        return False
    if name.endswith('.env') or name.endswith(PRIVATE_SUFFIXES):
        return False
    if any(fnmatch(name, pattern) for pattern in ('credentials*.json', 'service-account*.json')):
        return False
    if name.endswith(('.joblib', '.pkl', '.pickle')) and relative.as_posix() not in PUBLIC_MODELS:
        return False
    return True


def build_archive(output):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    # Final research notebooks belong in Git as code. Their executed outputs can
    # contain participant records; reject before creating any archive at all.
    for notebook in (ROOT / 'notebooks').glob('*_toba_health_insight_final.ipynb'):
        content = json.loads(notebook.read_text(encoding='utf-8'))
        if any(cell.get('outputs') for cell in content.get('cells', [])):
            raise ValueError('Notebook penelitian masih memiliki output. Simpan hasil eksekusi di data/private dan gunakan source notebook bersih sebelum membuat ZIP.')
    count = 0
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = sorted(d for d in dirs if d.lower() not in EXCLUDE_DIRS and not d.startswith('pytest-cache-files-'))
            for name in sorted(files):
                path = Path(folder) / name
                relative = path.relative_to(ROOT)
                if path.is_symlink() or path.resolve() == output or not include_file(relative):
                    continue
                archive.write(path, Path(ROOT.name) / relative)
                count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT.parent / 'mental-health-dashboard-source.zip')
    args = parser.parse_args()
    count = build_archive(args.output)
    print(f'ZIP berhasil dibuat: {args.output.resolve()} ({count} berkas)')


if __name__ == '__main__':
    main()

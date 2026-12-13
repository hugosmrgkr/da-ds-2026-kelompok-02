"""Build an explicit synthetic serving release, preserving CP1--CP3 artifacts.

Uses only the two committed SIM sample CSVs. Does not access a database or
private files and does not train the actual four-target H+7 research model.
Run with backend/requirements-demo.txt installed. Existing output is refused;
choose a fresh --output-dir when reproducing the release.
"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def generate_release(output_dir: Path) -> dict:
    from backend.app.baseline import run_experiment, load_experiment
    from backend.app.model_comparison import run_comparison
    from backend.app.model_registry import load_model

    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("Folder output sudah berisi file. Pilih --output-dir baru; artefak lama tidak ditimpa.")
    profiles = ROOT / "data/sample/Data_Responden_Sintetis.csv"
    daily = ROOT / "data/sample/Data_Harian_Sintetis.csv"
    baseline = run_experiment(profiles, daily, output_dir)
    comparison = run_comparison(profiles, daily, output_dir / "experiments")
    fingerprint = comparison["provenance"]["prepared_content_sha256"]
    if not load_experiment(output_dir)["available"]:
        raise RuntimeError("Baseline hasil generasi gagal diverifikasi.")
    _, info = load_model(output_dir / "experiments", source_kind="synthetic", data_version=fingerprint)
    if baseline["provenance"]["prepared_content_sha256"] != fingerprint:
        raise RuntimeError("Batch baseline dan perbandingan model tidak cocok.")
    summary = {
        "source_kind": "synthetic",
        "is_diagnosis": False,
        "target": "future_7d_mean_sbp",
        "history_days": 7,
        "horizon_days": 7,
        "baseline_run_id": baseline["run_id"],
        "comparison_run_id": comparison["run_id"],
        "prepared_content_sha256": fingerprint,
        "selected_model": info["selected_model"],
        "versions": comparison["provenance"]["versions"],
        "selection": comparison["selection"],
        "comparison": comparison["comparison"],
        "artifact_integrity_verified": True,
        "reason": "Release demo baru sesuai hasil preprocessing saat ini; artefak penelitian historis dipertahankan.",
    }
    (output_dir / "release.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    (output_dir / "README.md").write_text(
        "# Release demo CP4 — DATA SINTETIS / SIMULASI\n\n"
        "Release ini dibangun ulang dari dua CSV `data/sample/` memakai preprocessing proyek saat ini. "
        "Manifest dan hash baru berasal dari eksekusi, bukan penyesuaian fingerprint secara manual. "
        "Artefak historis pada direktori induk tetap dipertahankan.\n\n"
        "Target demo legacy adalah rerata SBP tujuh hari berikutnya dengan histori tujuh hari. "
        "Target aktual CP4 berbeda: empat nilai SBP/DBP pagi/malam tepat pada D+7 dengan histori tiga hari. "
        "Jangan gunakan artefak demo ini untuk data aktual.\n\n"
        f"- Baseline run: `{baseline['run_id']}`\n"
        f"- Comparison run: `{comparison['run_id']}`\n"
        f"- Batch: `{fingerprint}`\n"
        f"- Metode terpilih: {comparison['selected_model']}\n\n"
        "Skor lengkap dan pemilihan berdasarkan validation tersedia dalam `release.json` dan "
        "`experiments/comparison_metrics.json`. R² bukan persentase akurasi klinis. "
        "Hasil sintetis tidak membuktikan performa pada responden aktual.\n\n"
        "Reproduksi dari root: `python scripts/generate_demo_release.py --output-dir models/demo_reproduced`. "
        "Gunakan versi dependency pada `backend/requirements-demo.txt`; arahkan `MODEL_DIR` ke release yang dipilih.\n",
        encoding="utf-8"
    )
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "models/demo_cp4")
    args = parser.parse_args(argv)
    summary = generate_release(args.output_dir)
    print(json.dumps({key: summary[key] for key in (
        "source_kind", "baseline_run_id", "comparison_run_id", "prepared_content_sha256",
        "selected_model", "artifact_integrity_verified"
    )}, indent=2))


if __name__ == "__main__":
    main()

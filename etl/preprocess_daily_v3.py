"""Preprocessing-only CLI: tidak terhubung database dan tidak melakukan EDA."""
import argparse
import csv
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from backend.app.caffeine_v3 import (
    COFFEE_SERVING_ML, TEA_SERVING_ML, ENERGY_SERVING_ML, caffeine_total_ml,
)
from backend.app.lifestyle_v3 import LIFESTYLE_OUTPUT_FIELDS, preprocess_lifestyle
from backend.app.survey_schema_v3 import (
    ACTUAL_START, ACTUAL_END, SIMULATION_START, SIMULATION_END,
    CORE_OUTPUT_FIELDS, DEFAULT_INPUT, read_daily_v3,
)

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_PROCESSED = ROOT / "data/private/processed"
OUTPUT_FIELDS = (*CORE_OUTPUT_FIELDS, *LIFESTYLE_OUTPUT_FIELDS, "caffeine_total_ml")
ISSUE_FIELDS = ("source_row", "source_kind", "field", "code")
SOURCES = ("actual", "simulation", "unclassified")


def preprocess_row(number, raw, energy_serving_ml=ENERGY_SERVING_ML):
    record, issues = preprocess_lifestyle(number, raw)
    record["caffeine_total_ml"], caffeine_issues = caffeine_total_ml(number, raw, energy_serving_ml)
    issues.extend(caffeine_issues)
    for issue in issues:
        issue["source_kind"] = record["source_kind"]
    return record, issues


def write_csv(path, rows, columns):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)  # None -> sel kosong; nol tetap 0.


def run_preprocessing(input_path, output_dir, energy_serving_ml=ENERGY_SERVING_ML, *, confirm_all_actual=False):
    """Simpan hasil per sumber, tidak menimpa batch atau menyentuh CSV input."""
    if energy_serving_ml is not None and (type(energy_serving_ml) is not int or energy_serving_ml <= 0):
        raise ValueError("Volume standar saset energi harus integer positif")
    source = Path(input_path).resolve()
    target = Path(output_dir).resolve()
    if target == PRIVATE_PROCESSED.resolve() or not target.is_relative_to(PRIVATE_PROCESSED.resolve()):
        raise ValueError("Output wajib di subfolder data/private/processed/")
    if target.exists():
        raise ValueError("Folder output sudah ada; pilih nama batch baru agar tidak menimpa data")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    rows = read_daily_v3(source)
    buckets = {kind: [] for kind in SOURCES}
    all_issues = []
    historical_counts = Counter()
    for number, raw in rows:
        record, issues = preprocess_row(number, raw, energy_serving_ml)
        historical_counts[record["source_kind"]] += 1
        # Explicit user confirmation for this batch only. Preserve the old
        # date-based classification in the audit summary, not as verified truth.
        if confirm_all_actual and record["source_kind"] == "simulation":
            record["source_kind"] = "actual"
            for issue in issues:
                issue["source_kind"] = "actual"
        buckets[record["source_kind"]].append(record)
        all_issues.extend(issues)
    if hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
        raise ValueError("CSV input berubah selama preprocessing; jalankan ulang dengan file stabil")
    issues_by_source = Counter((i["source_kind"], i["field"], i["code"]) for i in all_issues)
    summary = {
        "stage": "preprocessing_only",
        "schema": "daily_v3_30_columns",
        "source_sha256": source_hash,
        "input_records": len(rows),
        "output_records": sum(map(len, buckets.values())),
        "source_counts": {kind: len(records) for kind, records in buckets.items()},
        "source_periods": {"actual": [str(ACTUAL_START), str(ACTUAL_END)],
                           "simulation": [str(SIMULATION_START), str(SIMULATION_END)]},
        "caffeine_conversion": {"coffee_ml_per_serving": COFFEE_SERVING_ML,
                                "tea_chocolate_ml_per_serving": TEA_SERVING_ML,
                                "energy_ml_per_sachet": energy_serving_ml,
                                "energy_conversion_basis": (
                                    "team_standard_estimate_200_ml_per_sachet"
                                    if energy_serving_ml == ENERGY_SERVING_ML
                                    else "historical_unconfirmed" if energy_serving_ml is None
                                    else "operator_configured_estimate"
                                ),
                                "quantity": "estimated_caffeinated_beverage_volume_ml",
                                "optional_packaged_blank": "no_additional_volume_reported; not measured zero"},
        "caffeine_missing_by_source": {kind: sum(r["caffeine_total_ml"] is None for r in records)
                                       for kind, records in buckets.items()},
        "parse_and_review_flags": [{"source_kind": s, "field": f, "code": c, "count": n}
                                   for (s, f, c), n in sorted(issues_by_source.items())],
        "sleep_unit": "minutes_rounded_half_up",
        "raw_modified": False, "database_changed": False,
        "quality_validation_completed": False, "eda_completed": False,
    }
    if confirm_all_actual:
        summary["source_periods"] = {"actual": [str(ACTUAL_START), str(SIMULATION_END)],
                                     "simulation": None}
        summary["source_classification"] = {
            "mode": "user_confirmed_actual_batch",
            "basis": "Explicit operator confirmation; not independently verified",
            "historical_date_based_counts": {kind: historical_counts[kind] for kind in SOURCES},
            "historical_source_periods": {
                "actual": [str(ACTUAL_START), str(ACTUAL_END)],
                "simulation": [str(SIMULATION_START), str(SIMULATION_END)],
            },
            "reclassified_records": historical_counts["simulation"],
            "provenance_review_required": historical_counts["simulation"] > 0,
            "note": "Earlier workbook provenance identified 3-8 Dec as simulation. Operator confirmation conflicts with that historical note; verify against original response records before final research analysis. Unclassified dates are not promoted.",
        }
    target.parent.mkdir(parents=True, exist_ok=True)
    # Tulis batch lengkap di staging sibling; publish hanya setelah semua file berhasil.
    with tempfile.TemporaryDirectory(prefix=".daily-v3-", dir=target.parent) as temp:
        staging = Path(temp) / "batch"
        staging.mkdir()
        for kind, records in buckets.items():
            write_csv(staging / f"catatan_harian_{kind}_preprocessed.csv", records, OUTPUT_FIELDS)
        write_csv(staging / "preprocessing_issues.csv", all_issues, ISSUE_FIELDS)
        (staging / "preprocessing_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if target.exists():
            raise ValueError("Folder output sudah dibuat proses lain")
        staging.rename(target)
    return summary


def positive_int(value):
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Harus integer positif") from exc
    if result <= 0:
        raise argparse.ArgumentTypeError("Harus integer positif")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", default=str(PRIVATE_PROCESSED / "daily_v3"))
    parser.add_argument("--energy-serving-ml", type=positive_int, default=ENERGY_SERVING_ML,
                        help="Estimasi ml per saset energi (default standar tim: 200 ml)")
    parser.add_argument("--confirm-all-actual", action="store_true",
                        help="Konfirmasi operator bahwa batch 28 Okt-8 Des aktual; catat perubahan provenans untuk review")
    args = parser.parse_args()
    try:
        summary = run_preprocessing(args.input, args.output_dir, args.energy_serving_ml,
                                    confirm_all_actual=args.confirm_all_actual)
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(2, f"Preprocessing gagal: {exc}\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("Output:", Path(args.output_dir).resolve())


if __name__ == "__main__":
    main()

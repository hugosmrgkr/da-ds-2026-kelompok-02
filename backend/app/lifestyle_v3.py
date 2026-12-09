"""Preprocessing aktivitas dan gaya hidup untuk Form Harian revisi."""
import argparse
import json
from decimal import Decimal, ROUND_HALF_UP

from .survey_schema import field
from .survey_schema_v3 import (
    DEFAULT_INPUT, LEGACY_SPECS, add_issue, parse_field, preprocess_core,
    preview, read_daily_v3,
)

ACTIVITY_FIELDS = ("light_minutes", "moderate_minutes", "heavy_minutes")
BINARY_FIELDS = ("salty_food", "fruit", "vegetable", "smoked", "medication")
LIFESTYLE_OUTPUT_FIELDS = (
    "activity_type", *ACTIVITY_FIELDS, "activity_total_minutes",
    "sleep_minutes", "salty_food", "fruit", "vegetable", "smoked",
    "smoke_count", "medication",
)
ACTIVITY_SPECS = {name: field(name, "integer", "menit", [0, 1440])
                  for name in ACTIVITY_FIELDS}


def preprocess_lifestyle(number, raw):
    """Keluarkan nilai terstandar; jangan imputasi, deduplikasi, atau load DB."""
    out, issues = preprocess_core(number, raw)
    out["activity_type"] = parse_field(raw, "activity_type", LEGACY_SPECS["activity_type"], number, issues)
    for name, spec in ACTIVITY_SPECS.items():
        out[name] = parse_field(raw, name, spec, number, issues)
    durations = [out[name] for name in ACTIVITY_FIELDS]
    out["activity_total_minutes"] = sum(durations) if all(v is not None for v in durations) else None
    if out["activity_total_minutes"] is not None and out["activity_total_minutes"] > 1440:
        add_issue(issues, number, "activity_total_minutes", "activity_total_exceeds_day")
        out["activity_total_minutes"] = None

    # Pertanyaan 20 meminta JAM. Gunakan parser tidur lama lalu ubah ke menit.
    hours = parse_field(raw, "sleep_hours", LEGACY_SPECS["sleep_hours"], number, issues)
    out["sleep_minutes"] = (int((Decimal(str(hours)) * 60).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                            if hours is not None else None)
    for name in BINARY_FIELDS + ("smoke_count",):
        out[name] = parse_field(raw, name, LEGACY_SPECS[name], number, issues)
    # Jangan menebak status merokok atau jumlahnya. Catat untuk validasi berikutnya.
    if out["smoked"] == "Tidak" and out["smoke_count"] is not None and out["smoke_count"] > 0:
        add_issue(issues, number, "smoke_count", "smoking_status_count_conflict")
    elif out["smoked"] == "Ya" and out["smoke_count"] is None:
        add_issue(issues, number, "smoke_count", "smoker_count_missing")
    # Sitting dan stress tidak ditanyakan lagi: tidak dibuat nol atau kategori palsu.
    return out, issues


def main():
    parser = argparse.ArgumentParser(description="Preview tahap 2 preprocessing Form Harian v3")
    parser.add_argument("--input", default=DEFAULT_INPUT)
    args = parser.parse_args()
    print(json.dumps(preview(read_daily_v3(args.input), preprocess_lifestyle), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

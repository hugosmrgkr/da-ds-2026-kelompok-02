#!/usr/bin/env python
"""Ekspor satu dataset aktual gabungan untuk Tension-dashboard.

Sumber:
- CSV profil mentah
- CSV harian hasil imputasi BP (hasil turunan dari CSV harian mentah)
- CSV audit imputasi BP individual

Normalisasi dan validasi utama tetap menggunakan backend.app.pipeline.prepare().
File sumber tidak diubah. Hasil utama berupa satu baris per respondent_id-tanggal.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = ROOT / "data/actual/raw/Data Awal Responden (Jawaban) - Form Responses 1 (1).csv"
DEFAULT_DAILY = ROOT / "data/actual/processed/Catatan_tensi_bp_imputed.csv"
DEFAULT_IMPUTATION_AUDIT = ROOT / "data/actual/processed/bp_imputation_audit.csv"
DEFAULT_OUTPUT = ROOT / "data/actual/processed/dataset_actual_clean.csv"
DEFAULT_QUALITY = ROOT / "data/actual/processed/dataset_actual_quality_report.json"

SESSION_PREFIX = {"Pagi": "morning", "Malam": "evening"}
BP_FIELDS = ("sbp1", "dbp1", "sbp2", "dbp2")
ESTIMATED_FIELDS = tuple(f"evening_{field}" for field in BP_FIELDS)
EXPECTED_PERSONAL_METHOD = "median_delta_riwayat_responden_yang_sama"


class ExportError(RuntimeError):
    """Kesalahan validasi saat menyusun dataset aktual final."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Gabungkan profil, catatan harian, dan sesi BP menjadi satu CSV aktual."
    )
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE,
                        help="CSV profil mentah.")
    parser.add_argument("--daily", type=Path, default=DEFAULT_DAILY,
                        help="CSV harian hasil imputasi BP individual.")
    parser.add_argument("--imputation-audit", type=Path, default=DEFAULT_IMPUTATION_AUDIT,
                        help="CSV audit nilai BP yang diestimasi.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="Lokasi CSV final.")
    parser.add_argument("--quality-report", type=Path, default=DEFAULT_QUALITY,
                        help="Lokasi laporan validasi JSON.")
    parser.add_argument("--expected-rows", type=int, default=570,
                        help="Jumlah observasi harian yang diharapkan; gunakan 0 untuk menonaktifkan.")
    parser.add_argument("--expected-respondents", type=int, default=19,
                        help="Jumlah responden yang diharapkan; gunakan 0 untuk menonaktifkan.")
    parser.add_argument("--expected-estimates", type=int, default=76,
                        help="Jumlah nilai BP hasil estimasi yang diharapkan; gunakan 0 untuk menonaktifkan.")
    return parser.parse_args()


def read_csv(path: Path, label: str) -> pd.DataFrame:
    if not path.is_file():
        raise ExportError(f"{label} tidak ditemukan: {path}")
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except Exception as exc:
        raise ExportError(f"Gagal membaca {label} ({path}): {exc}") from exc


def normalize_date(value: Any) -> str:
    """Ubah date/Timestamp/string tanggal menjadi YYYY-MM-DD secara konsisten."""
    if pd.isna(value) or str(value).strip() == "":
        raise ExportError("Ditemukan tanggal kosong saat menggabungkan dataset.")
    raw = str(value).strip()
    if len(raw) >= 10 and raw[4:5] == "-" and raw[7:8] == "-":
        parsed = pd.to_datetime(raw, errors="coerce", format="%Y-%m-%d")
    else:
        parsed = pd.to_datetime(raw, errors="coerce", dayfirst=True)
    if pd.isna(parsed):
        raise ExportError(f"Format tanggal tidak dikenali: {value!r}")
    return parsed.strftime("%Y-%m-%d")


def flatten_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Pisahkan conditions_json menjadi kolom agar mudah dipakai pada EDA."""
    row = dict(profile)
    conditions = row.pop("conditions_json", None)
    if conditions in (None, ""):
        return row
    if isinstance(conditions, str):
        try:
            conditions = json.loads(conditions)
        except json.JSONDecodeError as exc:
            raise ExportError(f"conditions_json tidak valid untuk ID {row.get('respondent_id')}: {exc}") from exc
    if not isinstance(conditions, dict):
        raise ExportError(f"conditions_json bukan objek untuk ID {row.get('respondent_id')}.")
    overlap = set(row).intersection(conditions)
    if overlap:
        raise ExportError(f"Nama kolom kondisi bertabrakan dengan kolom profil: {sorted(overlap)}")
    row.update(conditions)
    return row


def make_session_wide(sessions: list[dict[str, Any]], expected_keys: set[tuple[str, str]]) -> pd.DataFrame:
    """Pivot dua sesi menjadi kolom pagi/malam tanpa menggandakan baris harian."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    seen: set[tuple[str, str, str]] = set()

    for item in sessions:
        rid = str(item.get("respondent_id", "")).strip()
        date_key = normalize_date(item.get("date"))
        session_name = item.get("session")
        if session_name not in SESSION_PREFIX:
            raise ExportError(f"Jenis sesi tidak dikenal: {session_name!r} (ID {rid}, {date_key}).")

        prefix = SESSION_PREFIX[session_name]
        natural_key = (rid, date_key)
        duplicate_key = (rid, date_key, str(session_name))
        if duplicate_key in seen:
            raise ExportError(f"Sesi {session_name} duplikat untuk {rid} pada {date_key}.")
        seen.add(duplicate_key)

        target = rows.setdefault(natural_key, {"respondent_id": rid, "date": date_key})
        for source_field, value in item.items():
            if source_field in {"respondent_id", "date", "session"}:
                continue
            suffix = {"measured_at": "time", "before_activity": "context"}.get(source_field, source_field)
            target[f"{prefix}_{suffix}"] = value

    if set(rows) != expected_keys:
        missing = sorted(expected_keys - set(rows))[:5]
        extra = sorted(set(rows) - expected_keys)[:5]
        raise ExportError(
            "Kunci sesi tidak cocok dengan data harian. "
            f"Kunci tanpa sesi: {missing}; kunci sesi tanpa data harian: {extra}."
        )

    required_sessions = {(rid, day, name) for rid, day in expected_keys for name in SESSION_PREFIX}
    if seen != required_sessions:
        missing = sorted(required_sessions - seen)[:5]
        extra = sorted(seen - required_sessions)[:5]
        raise ExportError(f"Tidak setiap observasi memiliki tepat dua sesi. Hilang: {missing}; ekstra: {extra}.")

    result = pd.DataFrame(rows.values())
    return result


def read_imputation_audit(path: Path) -> pd.DataFrame:
    audit = read_csv(path, "Audit imputasi BP")
    required = {"respondent_id", "field", "estimated_value_mmHg"}
    missing = required - set(audit.columns)
    if missing:
        raise ExportError(f"Kolom audit imputasi tidak lengkap: {sorted(missing)}")

    date_column = "observation_date" if "observation_date" in audit.columns else "date" if "date" in audit.columns else None
    if date_column is None:
        raise ExportError("Audit imputasi harus memiliki kolom observation_date atau date.")

    audit = audit.copy()
    audit["respondent_id"] = audit["respondent_id"].astype(str).str.strip()
    audit["date_key"] = audit[date_column].map(normalize_date)
    audit["field"] = audit["field"].astype(str).str.strip()
    audit["estimated_value_mmHg"] = pd.to_numeric(audit["estimated_value_mmHg"], errors="coerce")
    if audit["estimated_value_mmHg"].isna().any():
        raise ExportError("Audit imputasi memiliki nilai estimated_value_mmHg yang bukan angka.")

    if "method" in audit.columns:
        methods = set(audit["method"].astype(str).str.strip())
        if methods != {EXPECTED_PERSONAL_METHOD}:
            raise ExportError(
                "Audit bukan hasil metode riwayat responden sendiri yang disepakati. "
                f"Metode ditemukan: {sorted(methods)}. Periksa file audit yang dipilih."
            )
    if "other_respondents_used" in audit.columns:
        other = audit["other_respondents_used"].astype(str).str.strip().str.casefold()
        if not other.isin({"false", "0", "no", "tidak"}).all():
            raise ExportError("Audit menunjukkan kemungkinan penggunaan data responden lain.")

    if not audit["field"].isin(ESTIMATED_FIELDS).all():
        unexpected = sorted(set(audit["field"]) - set(ESTIMATED_FIELDS))
        raise ExportError(f"Audit berisi field estimasi yang tidak diharapkan: {unexpected}")

    if audit.duplicated(["respondent_id", "date_key", "field"]).any():
        raise ExportError("Audit imputasi memiliki kunci ID-tanggal-field duplikat.")
    return audit


def merge_imputation_flags(dataset: pd.DataFrame, audit: pd.DataFrame,
                           expected_estimates: int) -> pd.DataFrame:
    audit_keys = set()
    value_lookup: dict[tuple[str, str, str], float] = {}
    for row in audit.itertuples(index=False):
        key = (str(row.respondent_id), str(row.date_key), str(row.field))
        audit_keys.add(key)
        value_lookup[key] = float(row.estimated_value_mmHg)

    if expected_estimates and len(audit) != expected_estimates:
        raise ExportError(f"Jumlah audit estimasi {len(audit)}, seharusnya {expected_estimates}.")

    dataset = dataset.copy()
    for field in ESTIMATED_FIELDS:
        flag = f"{field}_is_estimated"
        dataset[flag] = False

    for key in audit_keys:
        rid, day, field = key
        matches = dataset.index[(dataset["respondent_id"].astype(str) == rid) & (dataset["date"].astype(str) == day)]
        if len(matches) != 1:
            raise ExportError(f"Kunci audit tidak ditemukan tepat satu kali pada dataset: {key}.")
        index = matches[0]
        if field not in dataset.columns:
            raise ExportError(f"Kolom hasil estimasi tidak ada pada dataset: {field}.")
        actual_value = pd.to_numeric(pd.Series([dataset.at[index, field]]), errors="coerce").iloc[0]
        if pd.isna(actual_value) or abs(float(actual_value) - value_lookup[key]) > 1e-9:
            raise ExportError(
                f"Nilai di dataset tidak cocok dengan audit untuk {rid}, {day}, {field}: "
                f"dataset={actual_value}, audit={value_lookup[key]}"
            )
        dataset.at[index, f"{field}_is_estimated"] = True

    dataset["evening_bp_estimated_fields_count"] = dataset[
        [f"{field}_is_estimated" for field in ESTIMATED_FIELDS]
    ].sum(axis=1).astype(int)
    dataset["evening_bp_has_estimated_value"] = dataset["evening_bp_estimated_fields_count"].gt(0)
    return dataset


def main() -> int:
    args = parse_args()

    profile_raw = read_csv(args.profile, "CSV profil")
    daily_processed = read_csv(args.daily, "CSV harian hasil imputasi")
    imputation_audit = read_imputation_audit(args.imputation_audit)

    # Impor pipeline proyek agar aturan normalisasi selalu berasal dari satu sumber.
    # Pola import ini mengikuti skrip ETL proyek: backend ditambahkan ke sys.path.
    backend_path = ROOT / "backend"
    if str(backend_path) not in sys.path:
        sys.path.insert(0, str(backend_path))
    try:
        from app.pipeline import prepare
    except Exception as exc:
        raise ExportError(
            "Tidak dapat mengimpor backend.app.pipeline.prepare. Jalankan script dari root proyek "
            "dan pastikan dependensi backend sudah terpasang. Detail: " + str(exc)
        ) from exc

    profiles, days, sessions, quality = prepare(profile_raw, daily_processed, synthetic=False)

    profile_rows = [flatten_profile(row) for row in profiles]
    profile_df = pd.DataFrame(profile_rows)
    daily_df = pd.DataFrame(days)
    session_df = pd.DataFrame(sessions)

    if profile_df.empty or daily_df.empty:
        raise ExportError("Hasil preprocessing profil atau harian kosong.")
    if profile_df["respondent_id"].duplicated().any():
        raise ExportError("Hasil profil masih memiliki respondent_id duplikat.")
    if daily_df.duplicated(["respondent_id", "date"]).any():
        raise ExportError("Hasil harian masih memiliki pasangan respondent_id-date duplikat.")

    daily_df["date"] = daily_df["date"].map(normalize_date)
    profile_ids = set(profile_df["respondent_id"].astype(str))
    daily_ids = set(daily_df["respondent_id"].astype(str))
    if not daily_ids.issubset(profile_ids):
        raise ExportError(f"Ada ID harian tanpa profil: {sorted(daily_ids - profile_ids)}")

    expected_keys = set(zip(daily_df["respondent_id"].astype(str), daily_df["date"].astype(str)))
    session_wide = make_session_wide(sessions, expected_keys)

    # Satu baris = satu responden pada satu tanggal.
    dataset = daily_df.merge(profile_df, on="respondent_id", how="left", validate="many_to_one")
    dataset = dataset.merge(session_wide, on=["respondent_id", "date"], how="left", validate="one_to_one")
    if len(dataset) != len(daily_df):
        raise ExportError("Jumlah baris berubah setelah penggabungan; ekspor dibatalkan.")

    dataset = merge_imputation_flags(dataset, imputation_audit, args.expected_estimates)
    dataset = dataset.sort_values(["respondent_id", "date"]).reset_index(drop=True)

    if args.expected_rows and len(dataset) != args.expected_rows:
        raise ExportError(f"Jumlah baris final {len(dataset)}, seharusnya {args.expected_rows}.")
    if args.expected_respondents and dataset["respondent_id"].nunique() != args.expected_respondents:
        raise ExportError(
            f"Jumlah responden final {dataset['respondent_id'].nunique()}, "
            f"seharusnya {args.expected_respondents}."
        )
    if dataset.duplicated(["respondent_id", "date"]).any():
        raise ExportError("Dataset final masih memiliki pasangan ID-tanggal duplikat.")

    # Ekspor atomik: file final lama tidak ditimpa jika validasi gagal.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = args.output.with_suffix(args.output.suffix + ".tmp")
    dataset.to_csv(temp_output, index=False, encoding="utf-8-sig")
    os.replace(temp_output, args.output)

    missing_by_column = dataset.isna().sum().to_dict()
    report = {
        "source_type": "actual",
        "profile_source": str(args.profile),
        "daily_source": str(args.daily),
        "imputation_audit_source": str(args.imputation_audit),
        "output_file": str(args.output),
        "rows": int(len(dataset)),
        "columns": int(len(dataset.columns)),
        "respondents": int(dataset["respondent_id"].nunique()),
        "observation_dates": int(dataset["date"].nunique()),
        "unique_respondent_date_keys": int(dataset[["respondent_id", "date"]].drop_duplicates().shape[0]),
        "duplicate_respondent_date_keys": int(dataset.duplicated(["respondent_id", "date"]).sum()),
        "session_records_processed": int(len(session_df)),
        "estimated_bp_values": int(imputation_audit.shape[0]),
        "rows_with_estimated_bp": int(dataset["evening_bp_has_estimated_value"].sum()),
        "estimated_value_method": EXPECTED_PERSONAL_METHOD,
        "other_respondents_used_for_imputation": False,
        "missing_cells_total": int(dataset.isna().sum().sum()),
        "missing_values_by_column": {k: int(v) for k, v in missing_by_column.items() if int(v) > 0},
        "privacy_note": "Kolom nama langsung tidak diekspor; simpan file aktual di lokasi privat dan jangan commit ke Git.",
        "pipeline_quality": quality,
    }
    args.quality_report.parent.mkdir(parents=True, exist_ok=True)
    temp_report = args.quality_report.with_suffix(args.quality_report.suffix + ".tmp")
    temp_report.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(temp_report, args.quality_report)

    print("=" * 64)
    print("EKSPOR DATASET AKTUAL FINAL BERHASIL")
    print("=" * 64)
    print(f"File       : {args.output}")
    print(f"Baris      : {len(dataset)}")
    print(f"Kolom      : {len(dataset.columns)}")
    print(f"Responden  : {dataset['respondent_id'].nunique()}")
    print(f"Tanggal    : {dataset['date'].nunique()}")
    print(f"Estimasi BP: {len(imputation_audit)} nilai dari riwayat responden yang sama")
    print(f"Missing    : {int(dataset.isna().sum().sum())} sel (dipertahankan, tidak diisi sembarang)")
    print(f"Laporan    : {args.quality_report}")
    print("Raw CSV    : tidak diubah")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ExportError as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        raise SystemExit(2)

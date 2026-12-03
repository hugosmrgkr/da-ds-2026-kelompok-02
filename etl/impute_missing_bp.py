#!/usr/bin/env python
"""Estimate missing evening BP readings using respondent-level history.

This is a standalone preprocessing experiment for the Tension-dashboard project.
It does NOT modify the raw CSV and does NOT add columns to the processed CSV.
Only the four existing evening BP reading columns are filled when a whole
19-respondent final-day evening session is absent.

Important:
- Estimated values are not real measurements.
- An external audit CSV records every imputed value and its method.
- Do not use imputed BP values as ground-truth targets for model training/evaluation.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


# Zero-based column positions in the 28-column Google Forms daily export.
COL_ID = 1
COL_DATE = 2
MORNING_COLS = {
    "morning_sbp1": 4,
    "morning_dbp1": 5,
    "morning_sbp2": 6,
    "morning_dbp2": 7,
}
EVENING_COLS = {
    "evening_sbp1": 10,
    "evening_dbp1": 11,
    "evening_sbp2": 12,
    "evening_dbp2": 13,
}

TARGETS = list(EVENING_COLS.keys())
MORNING_FOR_TARGET = {
    "evening_sbp1": "morning_sbp1",
    "evening_dbp1": "morning_dbp1",
    "evening_sbp2": "morning_sbp2",
    "evening_dbp2": "morning_dbp2",
}

# Technical plausibility bounds already used by the project's BP review policy.
# These are data-validation bounds, not diagnostic thresholds.
SBP_MIN, SBP_MAX = 60, 260
DBP_MIN, DBP_MAX = 35, 170


class ImputationError(RuntimeError):
    """Raised when the source data do not match the expected imputation case."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Estimate missing evening BP readings without changing raw data."
    )
    parser.add_argument(
        "--input",
        default="data/actual/raw/Catatan tensi dan aktivitas harian (Real) - Data_Baru.csv",
        help="Path to the original daily CSV.",
    )
    parser.add_argument(
        "--output",
        default="data/actual/processed/Catatan_tensi_bp_imputed.csv",
        help="Output CSV. Existing columns are preserved; no columns are added.",
    )
    parser.add_argument(
        "--audit",
        default="data/actual/processed/bp_imputation_audit.csv",
        help="Separate audit CSV describing every estimated value.",
    )
    parser.add_argument(
        "--validation",
        default="data/actual/processed/bp_imputation_validation.csv",
        help="Separate walk-forward validation metrics CSV.",
    )
    parser.add_argument(
        "--expected-missing-rows",
        type=int,
        default=19,
        help="Expected number of rows missing all four evening BP readings.",
    )
    parser.add_argument(
        "--validation-days",
        type=int,
        default=5,
        help="Number of last complete dates used for walk-forward validation.",
    )
    parser.add_argument(
        "--ridge-alpha",
        type=float,
        default=10.0,
        help="Regularization strength for Ridge regression.",
    )
    return parser.parse_args()


def read_source(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise ImputationError(f"File input tidak ditemukan: {path}")

    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if len(df.columns) != 28:
        raise ImputationError(
            f"Struktur CSV tidak sesuai: diharapkan 28 kolom, ditemukan {len(df.columns)}. "
            "Jangan lanjutkan imputasi sebelum struktur sumber diperiksa."
        )

    header_id = str(df.columns[COL_ID]).casefold()
    header_date = str(df.columns[COL_DATE]).casefold()
    if "id responden" not in header_id or "tanggal pengamatan" not in header_date:
        raise ImputationError(
            "Header kolom ID/tanggal tidak sesuai posisi yang diharapkan. "
            "Skrip dihentikan untuk mencegah salah mengisi kolom."
        )
    return df


def make_model_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Build a private modeling frame; it is not the exported dataset."""
    frame = pd.DataFrame(
        {
            "respondent_id": raw.iloc[:, COL_ID].astype(str).str.strip(),
            "date": pd.to_datetime(
                raw.iloc[:, COL_DATE].astype(str).str.strip(),
                format="%d/%m/%Y",
                errors="coerce",
            ),
        }
    )

    for name, position in MORNING_COLS.items():
        frame[name] = pd.to_numeric(
            raw.iloc[:, position].astype(str).str.strip().replace("", np.nan),
            errors="coerce",
        )
    for name, position in EVENING_COLS.items():
        frame[name] = pd.to_numeric(
            raw.iloc[:, position].astype(str).str.strip().replace("", np.nan),
            errors="coerce",
        )

    if frame["respondent_id"].eq("").any():
        raise ImputationError("Ada ID responden kosong pada sumber data.")
    if frame["date"].isna().any():
        raise ImputationError("Ada tanggal pengamatan yang tidak dapat dibaca.")
    if frame.duplicated(["respondent_id", "date"]).any():
        raise ImputationError("Ada pasangan ID responden–tanggal yang duplikat.")

    # Any non-empty BP text that failed numeric conversion is a hard error.
    for name, position in {**MORNING_COLS, **EVENING_COLS}.items():
        raw_values = raw.iloc[:, position].astype(str).str.strip()
        bad = raw_values.ne("") & frame[name].isna()
        if bad.any():
            examples = raw_values[bad].head(3).tolist()
            raise ImputationError(
                f"Ada nilai nonnumerik pada {name}; contoh: {examples}. "
                "Periksa sumber sebelum imputasi."
            )

    frame = frame.sort_values(["respondent_id", "date"]).reset_index(drop=True)

    # The dataset is expected to contain daily consecutive observations per respondent.
    for respondent_id, group in frame.groupby("respondent_id", sort=False):
        gaps = group["date"].diff().dropna().dt.days
        if not gaps.eq(1).all():
            raise ImputationError(
                f"Riwayat tanggal responden {respondent_id} tidak berurutan harian. "
                "Fitur lag tidak aman dibentuk sebelum pola tanggal ditinjau."
            )

    return frame


def identify_missing_rows(frame: pd.DataFrame, expected_count: int) -> Tuple[pd.Series, pd.Timestamp]:
    target_empty = frame[TARGETS].isna()
    any_missing = target_empty.any(axis=1)
    all_missing = target_empty.all(axis=1)

    if (any_missing & ~all_missing).any():
        bad_rows = frame.loc[any_missing & ~all_missing, ["respondent_id", "date"]]
        raise ImputationError(
            "Ditemukan pembacaan malam yang hanya sebagian kosong. "
            "Skrip ini hanya menangani empat pembacaan malam yang seluruhnya kosong. "
            f"Contoh baris: {bad_rows.head(5).to_dict('records')}"
        )

    missing_count = int(all_missing.sum())
    if missing_count != expected_count:
        raise ImputationError(
            f"Jumlah baris dengan empat pembacaan malam kosong = {missing_count}, "
            f"sedangkan yang diharapkan {expected_count}. Periksa laporan kualitas "
            "terlebih dahulu; skrip tidak akan menebak kasus yang berbeda."
        )

    missing_dates = frame.loc[all_missing, "date"].drop_duplicates().tolist()
    if len(missing_dates) != 1:
        raise ImputationError(
            "Baris pengukuran malam kosong tersebar pada lebih dari satu tanggal. "
            "Kasus ini perlu ditinjau sebelum memilih metode imputasi."
        )

    target_date = missing_dates[0]
    if target_date != frame["date"].max():
        raise ImputationError(
            "Tanggal yang memiliki pembacaan malam kosong bukan tanggal terakhir. "
            "Skrip dihentikan karena ada risiko fitur historis/urutan waktu tidak sesuai."
        )

    missing_ids = frame.loc[all_missing, "respondent_id"]
    if missing_ids.nunique() != expected_count:
        raise ImputationError("ID responden pada tanggal target tidak unik.")

    # All four morning measurements are required to estimate the evening session.
    morning_cols = list(MORNING_COLS)
    if frame.loc[all_missing, morning_cols].isna().any().any():
        raise ImputationError(
            "Ada pengukuran pagi yang kosong pada baris target. "
            "Model yang dibuat tidak boleh menebak fitur pagi yang juga tidak tersedia."
        )

    return all_missing, target_date


def add_historical_features(frame: pd.DataFrame) -> Tuple[pd.DataFrame, List[str], List[str]]:
    """Create only past-looking features; current-day evening values are never used."""
    data = frame.copy()
    morning_features = list(MORNING_COLS)
    feature_columns = morning_features.copy()

    for target in TARGETS:
        grouped = data.groupby("respondent_id", sort=False)[target]
        lag1 = f"lag1_{target}"
        lag2 = f"lag2_{target}"
        roll3 = f"roll3_{target}"
        roll7 = f"roll7_{target}"

        data[lag1] = grouped.shift(1)
        data[lag2] = grouped.shift(2)
        data[roll3] = grouped.transform(
            lambda values: values.shift(1).rolling(window=3, min_periods=3).mean()
        )
        data[roll7] = grouped.transform(
            lambda values: values.shift(1).rolling(window=7, min_periods=5).mean()
        )
        feature_columns.extend([lag1, lag2, roll3, roll7])

    data["day_index"] = (data["date"] - data["date"].min()).dt.days.astype(float)
    feature_columns.append("day_index")

    return data, feature_columns, morning_features


def make_regression_pipeline(numeric_features: List[str], alpha: float) -> Pipeline:
    preprocess = ColumnTransformer(
        transformers=[
            ("numeric", StandardScaler(), numeric_features),
            (
                "respondent",
                OneHotEncoder(handle_unknown="ignore"),
                ["respondent_id"],
            ),
        ],
        remainder="drop",
    )
    return Pipeline(
        steps=[
            ("preprocess", preprocess),
            ("regression", Ridge(alpha=alpha)),
        ]
    )


def metrics(actual: np.ndarray, predicted: np.ndarray) -> Dict[str, float]:
    return {
        "mae": float(mean_absolute_error(actual, predicted)),
        "rmse": float(np.sqrt(mean_squared_error(actual, predicted))),
    }


def walk_forward_validation(
    data: pd.DataFrame,
    feature_columns: List[str],
    alpha: float,
    validation_days: int,
) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """Evaluate Ridge and simple baselines on the last observed dates only."""
    target_complete = data[TARGETS].notna().all(axis=1)
    feature_complete = data[feature_columns].notna().all(axis=1)
    valid = data.loc[target_complete & feature_complete].copy()

    complete_dates = sorted(valid["date"].unique())
    if len(complete_dates) <= validation_days:
        raise ImputationError("Tanggal lengkap tidak cukup untuk walk-forward validation.")

    validation_dates = complete_dates[-validation_days:]
    result_rows: List[dict] = []

    for target in TARGETS:
        morning_col = MORNING_FOR_TARGET[target]
        lag1_col = f"lag1_{target}"
        actual_all: List[float] = []
        prediction_all: Dict[str, List[float]] = {
            "ridge": [],
            "same_day_morning": [],
            "previous_evening": [],
            "mean_morning_and_previous_evening": [],
        }

        for validation_date in validation_dates:
            train = valid.loc[valid["date"] < validation_date]
            test = valid.loc[valid["date"] == validation_date]
            if len(train) < 100 or len(test) == 0:
                raise ImputationError(
                    f"Data training/validasi tidak cukup pada tanggal {validation_date.date()} "
                    f"(train={len(train)}, validation={len(test)})."
                )

            model = make_regression_pipeline(feature_columns, alpha)
            model.fit(train[feature_columns + ["respondent_id"]], train[target])
            ridge_prediction = model.predict(test[feature_columns + ["respondent_id"]])

            morning_prediction = test[morning_col].to_numpy(dtype=float)
            previous_prediction = test[lag1_col].to_numpy(dtype=float)
            average_prediction = (morning_prediction + previous_prediction) / 2.0

            actual_all.extend(test[target].to_numpy(dtype=float).tolist())
            prediction_all["ridge"].extend(ridge_prediction.astype(float).tolist())
            prediction_all["same_day_morning"].extend(morning_prediction.tolist())
            prediction_all["previous_evening"].extend(previous_prediction.tolist())
            prediction_all["mean_morning_and_previous_evening"].extend(
                average_prediction.tolist()
            )

        actual_array = np.asarray(actual_all, dtype=float)
        method_metrics = {
            method: metrics(actual_array, np.asarray(values, dtype=float))
            for method, values in prediction_all.items()
        }
        selected_method = min(
            method_metrics,
            key=lambda method: method_metrics[method]["mae"],
        )

        for method, score in method_metrics.items():
            result_rows.append(
                {
                    "target_field": target,
                    "method": method,
                    "validation_observations": len(actual_array),
                    "validation_dates": validation_days,
                    "mae_mmHg": round(score["mae"], 4),
                    "rmse_mmHg": round(score["rmse"], 4),
                    "selected_for_imputation": method == selected_method,
                }
            )

    validation_report = pd.DataFrame(result_rows)
    selected = (
        validation_report.loc[validation_report["selected_for_imputation"]]
        .set_index("target_field")["method"]
        .to_dict()
    )
    return validation_report, selected


def estimate_target(
    target: str,
    selected_method: str,
    train: pd.DataFrame,
    target_rows: pd.DataFrame,
    feature_columns: List[str],
    alpha: float,
) -> np.ndarray:
    if selected_method == "ridge":
        model = make_regression_pipeline(feature_columns, alpha)
        model.fit(train[feature_columns + ["respondent_id"]], train[target])
        return model.predict(target_rows[feature_columns + ["respondent_id"]])

    morning_col = MORNING_FOR_TARGET[target]
    if selected_method == "same_day_morning":
        return target_rows[morning_col].to_numpy(dtype=float)
    if selected_method == "previous_evening":
        return target_rows[f"lag1_{target}"].to_numpy(dtype=float)
    if selected_method == "mean_morning_and_previous_evening":
        return (
            target_rows[morning_col].to_numpy(dtype=float)
            + target_rows[f"lag1_{target}"].to_numpy(dtype=float)
        ) / 2.0

    raise ImputationError(f"Metode terpilih tidak dikenal: {selected_method}")


def main() -> int:
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)
    audit_path = Path(args.audit)
    validation_path = Path(args.validation)

    raw = read_source(input_path)
    frame = make_model_frame(raw)
    missing_mask, target_date = identify_missing_rows(
        frame, args.expected_missing_rows
    )

    data, feature_columns, _ = add_historical_features(frame)
    validation_report, selected_methods = walk_forward_validation(
        data,
        feature_columns,
        args.ridge_alpha,
        args.validation_days,
    )

    target_rows = data.loc[missing_mask].copy()
    train_mask = (
        data["date"].lt(target_date)
        & data[TARGETS].notna().all(axis=1)
        & data[feature_columns].notna().all(axis=1)
    )
    train = data.loc[train_mask].copy()

    if len(train) < 100:
        raise ImputationError(
            f"Jumlah training terlalu sedikit untuk estimasi yang diuji: {len(train)}."
        )
    if target_rows[feature_columns].isna().any().any():
        raise ImputationError(
            "Riwayat untuk sebagian responden tidak cukup untuk membentuk fitur estimasi."
        )

    # Estimate four original reading fields separately; no average is written
    # into a field that represents an individual first/second measurement.
    estimated: Dict[str, np.ndarray] = {}
    for target in TARGETS:
        predictions = estimate_target(
            target,
            selected_methods[target],
            train,
            target_rows,
            feature_columns,
            args.ridge_alpha,
        )
        estimated[target] = np.rint(predictions).astype(int)

    # Check technical validity before writing. Do not silently repair predictions.
    for sbp_name, dbp_name in [
        ("evening_sbp1", "evening_dbp1"),
        ("evening_sbp2", "evening_dbp2"),
    ]:
        sbp_values = estimated[sbp_name]
        dbp_values = estimated[dbp_name]
        if ((sbp_values < SBP_MIN) | (sbp_values > SBP_MAX)).any():
            raise ImputationError(f"Estimasi {sbp_name} di luar batas teknis proyek.")
        if ((dbp_values < DBP_MIN) | (dbp_values > DBP_MAX)).any():
            raise ImputationError(f"Estimasi {dbp_name} di luar batas teknis proyek.")
        if (sbp_values <= dbp_values).any():
            raise ImputationError(
                f"Estimasi {sbp_name} tidak selalu lebih besar daripada {dbp_name}. "
                "Tidak ada koreksi otomatis; hasil perlu ditinjau."
            )

    # Copy raw data and fill only the four existing evening BP columns.
    output = raw.copy()
    audit_rows: List[dict] = []
    target_indices = list(target_rows.index)
    for target in TARGETS:
        csv_position = EVENING_COLS[target]
        validation_row = validation_report.loc[
            (validation_report["target_field"] == target)
            & (validation_report["method"] == selected_methods[target])
        ].iloc[0]
        for local_position, frame_index in enumerate(target_indices):
            value = int(estimated[target][local_position])
            output.iat[frame_index, csv_position] = str(value)
            audit_rows.append(
                {
                    "respondent_id": frame.loc[frame_index, "respondent_id"],
                    "observation_date": target_date.strftime("%Y-%m-%d"),
                    "session": "Malam",
                    "field": target,
                    "original_value": "",
                    "estimated_value_mmHg": value,
                    "method": selected_methods[target],
                    "validation_mae_mmHg": validation_row["mae_mmHg"],
                    "validation_rmse_mmHg": validation_row["rmse_mmHg"],
                    "value_type": "ESTIMATED_NOT_MEASURED",
                }
            )

    # Confirm the target BP fields are complete after imputation.
    for target, position in EVENING_COLS.items():
        remaining = output.iloc[:, position].astype(str).str.strip().eq("").sum()
        if remaining:
            raise ImputationError(
                f"Masih ada {remaining} nilai kosong pada kolom {target} setelah proses."
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    validation_path.parent.mkdir(parents=True, exist_ok=True)

    output.to_csv(output_path, index=False, encoding="utf-8-sig")
    pd.DataFrame(audit_rows).to_csv(audit_path, index=False, encoding="utf-8-sig")
    validation_report.to_csv(validation_path, index=False, encoding="utf-8-sig")

    summary = {
        "source_file": str(input_path),
        "output_file": str(output_path),
        "target_date": target_date.strftime("%Y-%m-%d"),
        "respondents_imputed": int(missing_mask.sum()),
        "imputed_fields_per_respondent": len(TARGETS),
        "total_estimated_values": int(missing_mask.sum() * len(TARGETS)),
        "training_rows": int(len(train)),
        "validation_dates": int(args.validation_days),
        "selected_methods": selected_methods,
        "columns_before": int(len(raw.columns)),
        "columns_after": int(len(output.columns)),
        "raw_file_modified": False,
        "warning": (
            "Estimated BP readings are not real measurements. Keep the audit file. "
            "Do not use estimated values as ground-truth targets in model training/evaluation. "
            "Evening measurement time and evening context were not estimated by this script."
        ),
    }
    summary_path = output_path.with_name("bp_imputation_summary.json")
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("IMPUTATION SELESAI")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("\nPerbandingan validasi (walk-forward, tanggal terakhir yang lengkap):")
    print(
        validation_report.sort_values(["target_field", "mae_mmHg"]).to_string(index=False)
    )
    print("\nFile yang dibuat:")
    print(f"- Dataset hasil estimasi : {output_path}")
    print(f"- Audit estimasi         : {audit_path}")
    print(f"- Metrik validasi        : {validation_path}")
    print(f"- Ringkasan              : {summary_path}")
    print("\nCSV mentah tidak diubah. Kolom tidak ditambah.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ImputationError as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        raise SystemExit(2)


#!/usr/bin/env python
"""
Estimasi tekanan darah malam yang kosong.

Metode:
Tekanan darah pagi pada tanggal target
+ median selisih tekanan darah malam dan pagi
dari riwayat responden yang sama.

CSV mentah tidak diubah.
Nilai estimasi dicatat dalam audit terpisah.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Tuple

import numpy as np
import pandas as pd


# ============================================================
# 1. KONFIGURASI PROJECT DAN FILE
# ============================================================

ROOT = Path(__file__).resolve().parents[1]

INPUT = (
    ROOT / "data/actual/raw/"
    "Catatan tensi dan aktivitas harian (Real) - Data_Baru.csv"
)

OUTPUT_DIR = ROOT / "data/actual/processed"

OUTPUT = OUTPUT_DIR / "Catatan_tensi_bp_imputed.csv"
AUDIT = OUTPUT_DIR / "bp_imputation_audit.csv"
VALIDATION = OUTPUT_DIR / "bp_imputation_validation.csv"
SUMMARY = OUTPUT_DIR / "bp_imputation_summary.json"
STRUCTURE_AUDIT = OUTPUT_DIR / "bp_imputation_structure_repair_audit.csv"

EXPECTED_MISSING_ROWS = 19
VALIDATION_DAYS = 5
MIN_HISTORY_DAYS = 5


# ============================================================
# 2. NAMA KOLOM SESUAI CSV
# ============================================================

ID_COL = "1. ID Responden"
DATE_COL = "2. Tanggal pengamatan"

EVENING_TIME_COL = (
    "10. Pukul berapa Anda mengukur tekanan darah malam ini?"
)

EVENING_CONTEXT_COL = (
    "15. Dalam 30 menit sebelum pengukuran malam, "
    "apakah Anda melakukan salah satu kegiatan berikut?"
)

ACTIVITY_TYPE_COL = (
    "16. Aktivitas fisik atau olahraga apa yang Anda lakukan hari ini?"
)

MORNING_COLS = {
    "morning_sbp1":
        "4. Berapa angka atas (sistolik) pada pembacaan pertama?",

    "morning_dbp1":
        "6. Berapa angka bawah (diastolik) pada pembacaan pertama?",

    "morning_sbp2":
        "7. Berapa angka atas (sistolik) pada pembacaan kedua?",

    "morning_dbp2":
        "8. Berapa angka bawah (diastolik) pada pembacaan kedua?",
}

EVENING_COLS = {
    "evening_sbp1":
        "11. Berapa angka atas (sistolik) pada pembacaan pertama?",

    "evening_dbp1":
        "12. Berapa angka bawah (diastolik) pada pembacaan pertama?",

    "evening_sbp2":
        "13. Berapa angka atas (sistolik) pada pembacaan kedua?",

    "evening_dbp2":
        "14. Berapa angka bawah (diastolik) pada pembacaan kedua?",
}

MORNING_FOR_TARGET = {
    "evening_sbp1": "morning_sbp1",
    "evening_dbp1": "morning_dbp1",
    "evening_sbp2": "morning_sbp2",
    "evening_dbp2": "morning_dbp2",
}

BP_BOUNDS = {
    "morning_sbp1": (60, 260),
    "morning_sbp2": (60, 260),
    "evening_sbp1": (60, 260),
    "evening_sbp2": (60, 260),

    "morning_dbp1": (35, 170),
    "morning_dbp2": (35, 170),
    "evening_dbp1": (35, 170),
    "evening_dbp2": (35, 170),
}

TARGETS = list(EVENING_COLS)


# ============================================================
# 3. FUNGSI BANTUAN
# ============================================================

def stop(message: str) -> None:
    raise ValueError(message)


def clean_text(value) -> str:
    if pd.isna(value):
        return ""

    return str(value).strip()


def find_header(df: pd.DataFrame, prefix: str) -> str:

    matches = [
        column
        for column in df.columns
        if column.startswith(prefix)
    ]

    if len(matches) != 1:
        stop(
            f"Header dengan awalan {prefix!r} "
            "tidak ditemukan secara unik."
        )

    return matches[0]


# ============================================================
# 4. MEMBACA DATA MENTAH
# ============================================================

def read_source() -> pd.DataFrame:

    if not INPUT.exists():
        stop(f"File tidak ditemukan: {INPUT}")

    raw = pd.read_csv(
        INPUT,
        dtype=str,
        keep_default_na=False,
        encoding="utf-8-sig",
    )

    required = [
        ID_COL,
        DATE_COL,
        EVENING_TIME_COL,
        EVENING_CONTEXT_COL,
        ACTIVITY_TYPE_COL,
        *MORNING_COLS.values(),
        *EVENING_COLS.values(),
    ]

    missing_headers = [
        column
        for column in required
        if column not in raw.columns
    ]

    if missing_headers:
        stop(
            "Header CSV tidak ditemukan: "
            + "; ".join(missing_headers)
        )

    return raw


# ============================================================
# 5. MEMPERBAIKI STRUKTUR BARIS R0018 JIKA BERGESER
# ============================================================

def repair_known_malformed_row(
    raw: pd.DataFrame,
) -> Tuple[pd.DataFrame, List[dict]]:

    """
    Memeriksa baris R0018 tanggal 26/11/2026.

    Jika ditemukan pola pergeseran kolom yang sudah
    ditampilkan pada output terminal, jawaban dikembalikan
    ke posisi yang benar di DataFrame dalam memori.

    File CSV mentah tidak diubah.
    """

    result = raw.copy(deep=True)

    mask = (
        result[ID_COL].astype(str).str.strip().eq("R0018")
        &
        result[DATE_COL].astype(str).str.strip().eq("26/11/2026")
    )

    found = result.index[mask]

    if len(found) != 1:
        stop(
            "Baris R0018 tanggal 26/11/2026 "
            "tidak ditemukan secara unik."
        )

    index = found[0]

    sitting = find_header(result, "19.")
    sleep = find_header(result, "20.")
    salty = find_header(result, "21.")
    fruit = find_header(result, "22.")
    vegetable = find_header(result, "23.")
    caffeine = find_header(result, "24.")
    smoking = find_header(result, "25.")
    smoking_count = find_header(
        result,
        "Berapa kali anda merokok"
    )
    medication = find_header(result, "26.")
    stress = find_header(result, "27.")

    activity_minutes = find_header(result, "17.")
    heavy_minutes = find_header(result, "18.")

    def value(column):
        return clean_text(result.at[index, column])

    # Pola pergeseran yang ditemukan pada terminal.
    shifted = (
        value(EVENING_TIME_COL) == "0"
        and value(EVENING_COLS["evening_sbp1"]) == "0"

        and value(EVENING_COLS["evening_dbp1"])
        == "Kurang dari 4 jam"

        and value(EVENING_COLS["evening_sbp2"]) == "6.0"

        and value(EVENING_COLS["evening_dbp2"])
        == "Tidak sama sekali"

        and value(EVENING_CONTEXT_COL) == "1 porsi"
        and value(ACTIVITY_TYPE_COL) == "1 porsi"

        and value(activity_minutes) == "1 gelas"

        and value(heavy_minutes)
        == "Tidak berlaku karena saya tidak merokok"

        and value(sitting) == ""

        and value(sleep)
        == "Saya tidak menggunakan obat tekanan darah"

        and value(salty) == "3 = Sedang"

        and all(
            value(column) == ""
            for column in [
                fruit,
                vegetable,
                caffeine,
                smoking,
                smoking_count,
                medication,
                stress,
            ]
        )
    )

    # Jika struktur sudah benar, jangan mengubah apa pun.
    if not shifted:
        return result, []

    # Kembalikan jawaban ke kolom yang semestinya.
    # Kolom yang jawabannya tidak diketahui tetap kosong.

    corrections = {

        EVENING_TIME_COL: "",

        EVENING_COLS["evening_sbp1"]: "",
        EVENING_COLS["evening_dbp1"]: "",
        EVENING_COLS["evening_sbp2"]: "",
        EVENING_COLS["evening_dbp2"]: "",

        EVENING_CONTEXT_COL: "",
        ACTIVITY_TYPE_COL: "",
        activity_minutes: "",
        heavy_minutes: "",

        sitting: "Kurang dari 4 jam",
        sleep: "6.0",
        salty: "Tidak sama sekali",

        fruit: "1 porsi",
        vegetable: "1 porsi",
        caffeine: "1 gelas",

        smoking: "Tidak berlaku karena saya tidak merokok",
        smoking_count: "",

        medication: "Saya tidak menggunakan obat tekanan darah",
        stress: "3 = Sedang",
    }

    for column, new_value in corrections.items():
        result.at[index, column] = new_value

    repair_log = [
        {
            "respondent_id": "R0018",
            "date": "26/11/2026",
            "action": "perbaikan_pergeseran_kolom_di_memori",
            "description": (
                "Jawaban dikembalikan berdasarkan pola baris "
                "yang diverifikasi dari output terminal."
            ),
            "raw_csv_modified": False,
            "evening_bp_values": "tetap kosong",
        }
    ]

    return result, repair_log


# ============================================================
# 6. VALIDASI DAN KONVERSI TEKANAN DARAH
# ============================================================

def build_frame(raw: pd.DataFrame) -> pd.DataFrame:

    frame = pd.DataFrame({

        "source_row": np.arange(len(raw), dtype=int),

        "respondent_id":
            raw[ID_COL].astype(str).str.strip(),

        "date": pd.to_datetime(
            raw[DATE_COL].astype(str).str.strip(),
            format="%d/%m/%Y",
            errors="coerce",
        ),
    })

    if frame["respondent_id"].eq("").any():
        stop("Ditemukan ID responden kosong.")

    if frame["date"].isna().any():

        bad = raw.loc[
            frame["date"].isna(),
            [ID_COL, DATE_COL],
        ]

        stop(
            "Tanggal tidak valid:\n"
            + bad.to_string(index=False)
        )

    if frame.duplicated(
        ["respondent_id", "date"]
    ).any():

        stop(
            "Ditemukan duplikasi kombinasi "
            "ID responden dan tanggal."
        )

    all_bp_columns = {
        **MORNING_COLS,
        **EVENING_COLS,
    }

    for field, column in all_bp_columns.items():

        original = raw[column].astype(str).str.strip()

        numeric = pd.to_numeric(
            original.mask(original.eq("")),
            errors="coerce",
        )

        invalid = (
            original.ne("")
            & numeric.isna()
        )

        if invalid.any():

            bad = raw.loc[
                invalid,
                [ID_COL, DATE_COL, column],
            ]

            stop(
                f"Nilai bukan angka pada kolom {column}:\n"
                + bad.to_string(index=False)
            )

        lower, upper = BP_BOUNDS[field]

        outside = (
            numeric.notna()
            & ~numeric.between(lower, upper)
        )

        if outside.any():

            bad = raw.loc[
                outside,
                [ID_COL, DATE_COL, column],
            ].copy()

            bad["nilai_numerik"] = numeric.loc[outside]

            stop(
                f"Nilai di luar rentang teknis pada "
                f"{column}:\n"
                + bad.to_string(index=False)
            )

        frame[field] = numeric

    frame = frame.sort_values(
        ["respondent_id", "date"]
    ).reset_index(drop=True)

    for rid, group in frame.groupby(
        "respondent_id",
        sort=False,
    ):

        gaps = (
            group["date"]
            .diff()
            .dropna()
            .dt.days
        )

        if not gaps.eq(1).all():

            stop(
                f"Tanggal pengamatan responden {rid} "
                "tidak berurutan setiap hari."
            )

    return frame


# ============================================================
# 7. MENEMUKAN 19 SESI MALAM YANG KOSONG
# ============================================================

def find_targets(frame: pd.DataFrame):

    all_missing = frame[TARGETS].isna().all(axis=1)

    partially_missing = (
        frame[TARGETS].isna().any(axis=1)
        & ~all_missing
    )

    if partially_missing.any():

        problem = frame.loc[
            partially_missing,
            ["respondent_id", "date", *TARGETS],
        ]

        stop(
            "Ada sesi malam yang hanya sebagian kosong:\n"
            + problem.to_string(index=False)
        )

    targets = frame.loc[all_missing].copy()

    if len(targets) != EXPECTED_MISSING_ROWS:

        stop(
            f"Ditemukan {len(targets)} sesi malam kosong; "
            f"diharapkan {EXPECTED_MISSING_ROWS}."
        )

    dates = targets["date"].drop_duplicates()

    if (
        len(dates) != 1
        or dates.iloc[0] != frame["date"].max()
    ):

        stop(
            "Sesi malam kosong tidak berada "
            "pada satu tanggal terakhir yang sama."
        )

    if (
        targets["respondent_id"].nunique()
        != EXPECTED_MISSING_ROWS
    ):

        stop(
            "ID responden pada sesi malam kosong tidak unik."
        )

    if targets[list(MORNING_COLS)].isna().any().any():

        stop(
            "Ada pengukuran pagi pada tanggal target yang kosong."
        )

    return targets, dates.iloc[0]


# ============================================================
# 8. MENGHITUNG MEDIAN SELISIH MILIK RESPONDEN SENDIRI
# ============================================================

def personal_delta(
    history: pd.DataFrame,
    target: str,
) -> Tuple[float, int]:

    morning = MORNING_FOR_TARGET[target]

    usable = history[
        [target, morning]
    ].dropna()

    if len(usable) < MIN_HISTORY_DAYS:

        stop(
            f"Riwayat pribadi tidak cukup untuk {target}: "
            f"{len(usable)} hari."
        )

    delta = (
        usable[target] - usable[morning]
    ).median()

    return float(delta), int(len(usable))


# ============================================================
# 9. VALIDASI METODE ESTIMASI
# ============================================================

def validate_method(frame: pd.DataFrame) -> pd.DataFrame:

    complete = frame.loc[
        frame[TARGETS].notna().all(axis=1)
    ].copy()

    dates = sorted(
        complete["date"].unique()
    )

    if len(dates) <= VALIDATION_DAYS:
        stop("Tanggal lengkap tidak cukup untuk validasi.")

    test_dates = dates[-VALIDATION_DAYS:]

    results = []

    for target in TARGETS:

        morning = MORNING_FOR_TARGET[target]

        errors = []
        respondents = set()

        for test_date in test_dates:

            test_rows = complete.loc[
                complete["date"].eq(test_date)
            ]

            for _, test in test_rows.iterrows():

                rid = test["respondent_id"]

                # Hanya riwayat responden yang sedang diuji.
                own_history = complete.loc[
                    complete["respondent_id"].eq(rid)
                    &
                    complete["date"].lt(test_date)
                ]

                delta, _ = personal_delta(
                    own_history,
                    target,
                )

                prediction = (
                    float(test[morning]) + delta
                )

                errors.append(
                    prediction - float(test[target])
                )

                respondents.add(rid)

        errors = np.asarray(errors, dtype=float)

        results.append({

            "target_field": target,

            "validation_observations": int(len(errors)),

            "validation_dates": int(len(test_dates)),

            "respondents_evaluated": int(len(respondents)),

            "MAE_mmHg": round(
                float(np.mean(np.abs(errors))),
                4,
            ),

            "RMSE_mmHg": round(
                float(np.sqrt(np.mean(errors ** 2))),
                4,
            ),

            "data_responden_lain_digunakan": False,
        })

    return pd.DataFrame(results)


# ============================================================
# 10. ESTIMASI 76 NILAI TEKANAN DARAH
# ============================================================

def estimate_missing(
    raw: pd.DataFrame,
    frame: pd.DataFrame,
    targets: pd.DataFrame,
):

    output = raw.copy(deep=True)

    audit = []

    values_by_id = {}

    target_date = targets["date"].iloc[0]

    for _, target_row in targets.iterrows():

        rid = target_row["respondent_id"]

        # HANYA memakai data responden yang sama
        # dan tanggal sebelum tanggal target.
        own_history = frame.loc[
            frame["respondent_id"].eq(rid)
            &
            frame["date"].lt(target_date)
        ]

        values_by_id[rid] = {}

        for target in TARGETS:

            morning = MORNING_FOR_TARGET[target]

            delta, history_days = personal_delta(
                own_history,
                target,
            )

            estimate = int(
                np.floor(
                    float(target_row[morning])
                    + delta
                    + 0.5
                )
            )

            lower, upper = BP_BOUNDS[target]

            if not lower <= estimate <= upper:

                stop(
                    f"Estimasi {target} untuk {rid} "
                    f"di luar rentang: {estimate}."
                )

            values_by_id[rid][target] = estimate

            audit.append({

                "respondent_id": rid,

                "date": target_date.strftime("%Y-%m-%d"),

                "field": target,

                "morning_value_same_day":
                    float(target_row[morning]),

                "median_delta_personal_history":
                    round(delta, 4),

                "personal_history_days":
                    history_days,

                "estimated_value_mmHg":
                    estimate,

                "value_type":
                    "ESTIMASI_BUKAN_PENGUKURAN",

                "other_respondents_used": False,
            })

    # Pemeriksaan hubungan sistolik dan diastolik.
    for rid, values in values_by_id.items():

        if (
            values["evening_sbp1"]
            <= values["evening_dbp1"]
        ):

            stop(
                f"Sistolik pertama <= diastolik pertama "
                f"untuk {rid}."
            )

        if (
            values["evening_sbp2"]
            <= values["evening_dbp2"]
        ):

            stop(
                f"Sistolik kedua <= diastolik kedua "
                f"untuk {rid}."
            )

    # Masukkan nilai ke baris berdasarkan ID + tanggal.
    # Tidak bergantung pada urutan DataFrame setelah sorting.
    for rid, values in values_by_id.items():

        matches = raw.index[
            raw[ID_COL].astype(str).str.strip().eq(rid)
            &
            raw[DATE_COL].astype(str).str.strip().eq(
                target_date.strftime("%d/%m/%Y")
            )
        ]

        if len(matches) != 1:

            stop(
                f"Baris sumber untuk {rid} "
                "tidak ditemukan secara unik."
            )

        row_index = matches[0]

        for target, value in values.items():

            output.at[
                row_index,
                EVENING_COLS[target],
            ] = str(value)

    return output, pd.DataFrame(audit)


# ============================================================
# 11. PROSES UTAMA
# ============================================================

def main():

    print("[1/6] Membaca CSV mentah...")

    raw_original = read_source()

    print(
        f"      {len(raw_original)} baris, "
        f"{len(raw_original.columns)} kolom"
    )

    print("[2/6] Memeriksa struktur baris R0018...")

    raw_working, repair_audit = repair_known_malformed_row(
        raw_original
    )

    if repair_audit:

        print(
            "      Baris R0018 direkonstruksi di memori."
        )

    else:

        print(
            "      Struktur baris sudah sejajar; "
            "tidak perlu diperbaiki."
        )

    print("[3/6] Memvalidasi data tekanan darah...")

    frame = build_frame(raw_working)

    targets, target_date = find_targets(frame)

    print(
        f"      Ditemukan {len(targets)} sesi malam kosong "
        f"pada {target_date:%d/%m/%Y}."
    )

    print("[4/6] Menguji metode estimasi...")

    validation = validate_method(frame)

    print("[5/6] Mengestimasi berdasarkan riwayat pribadi...")

    output, audit = estimate_missing(
        raw_working,
        frame,
        targets,
    )

    if len(audit) != EXPECTED_MISSING_ROWS * 4:

        stop(
            f"Jumlah estimasi bukan 76, "
            f"melainkan {len(audit)}."
        )

    # Pastikan empat kolom malam sudah terisi.
    target_ids = targets["respondent_id"].tolist()

    for column in EVENING_COLS.values():

        check = output.loc[
            output[ID_COL].astype(str).str.strip().isin(target_ids)
            &
            output[DATE_COL].astype(str).str.strip().eq(
                target_date.strftime("%d/%m/%Y")
            ),
            column,
        ].astype(str).str.strip()

        if (
            len(check) != EXPECTED_MISSING_ROWS
            or check.eq("").any()
        ):

            stop(
                f"Masih ada nilai kosong pada "
                f"kolom hasil estimasi {column}."
            )

    # Pastikan hanya empat kolom BP malam pada 19 baris
    # target yang berubah akibat proses estimasi.
    expected_changes = set()

    for rid in target_ids:

        row_indices = raw_working.index[
            raw_working[ID_COL].astype(str).str.strip().eq(rid)
            &
            raw_working[DATE_COL].astype(str).str.strip().eq(
                target_date.strftime("%d/%m/%Y")
            )
        ]

        if len(row_indices) != 1:
            stop(f"Baris target {rid} tidak unik.")

        for column in EVENING_COLS.values():

            expected_changes.add(
                (row_indices[0], column)
            )

    actual_changes = set()

    for index in raw_working.index:

        for column in raw_working.columns:

            before = str(
                raw_working.at[index, column]
            )

            after = str(
                output.at[index, column]
            )

            if before != after:

                actual_changes.add(
                    (index, column)
                )

    if actual_changes != expected_changes:

        stop(
            "Terdapat perubahan selain empat bacaan "
            "tekanan darah malam pada 19 baris target."
        )

    # Simpan hasil ke folder processed.
    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    output.to_csv(
        OUTPUT,
        index=False,
        encoding="utf-8-sig",
    )

    audit.to_csv(
        AUDIT,
        index=False,
        encoding="utf-8-sig",
    )

    validation.to_csv(
        VALIDATION,
        index=False,
        encoding="utf-8-sig",
    )

    pd.DataFrame(repair_audit).to_csv(
        STRUCTURE_AUDIT,
        index=False,
        encoding="utf-8-sig",
    )

    summary = {

        "source_file": str(INPUT),

        "output_file": str(OUTPUT),

        "target_date": target_date.strftime("%Y-%m-%d"),

        "respondents_imputed":
            int(targets["respondent_id"].nunique()),

        "estimated_values": int(len(audit)),

        "method": (
            "Nilai pagi pada hari target + median "
            "selisih malam-pagi dari riwayat responden yang sama."
        ),

        "other_respondents_used": False,

        "personal_history_days": sorted(
            audit["personal_history_days"].unique().tolist()
        ),

        "raw_csv_modified": False,

        "structure_repair_applied_in_memory":
            bool(repair_audit),

        "warning": (
            "Nilai tekanan darah malam adalah estimasi, "
            "bukan hasil pengukuran. Waktu dan konteks "
            "pengukuran malam tidak diestimasi."
        ),
    }

    SUMMARY.write_text(
        json.dumps(
            summary,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("[6/6] BERHASIL")

    print(
        json.dumps(
            summary,
            indent=2,
            ensure_ascii=False,
        )
    )

    print("\nHASIL VALIDASI:")

    print(
        validation.to_string(index=False)
    )

    print("\nFILE HASIL:")

    print(f"- Dataset      : {OUTPUT}")
    print(f"- Audit        : {AUDIT}")
    print(f"- Validasi     : {VALIDATION}")
    print(f"- Audit struktur: {STRUCTURE_AUDIT}")
    print(f"- Ringkasan    : {SUMMARY}")


if __name__ == "__main__":

    try:
        main()

    except (ValueError, KeyError, OSError) as error:

        print(f"\nERROR: {error}")

        raise SystemExit(1)

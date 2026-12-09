"""
Preprocessing Data Responden Hipertensi
=======================================
1. Normalisasi Format Waktu: menghilangkan detik (HH:MM:SS -> HH:MM) pada jam ukur pagi & malam.
2. Penyederhanaan Kepatuhan Obat: mengubah opsi jawaban menjadi 'Ya' dan 'Tidak' saja.
"""

from pathlib import Path
import pandas as pd

# ─── Path Input & Output ──────────────────────────────────────────────────────
INPUT_PATH = Path(r"C:/Users/USER/.gemini/antigravity/brain/8a0fe39f-5d47-44c5-a6cb-393780409bb1/.user_uploaded/media_1795823554613_4d469b6f.xlsx")
OUTPUT_PATH = Path(r"C:/Users/USER/.gemini/antigravity/brain/8a0fe39f-5d47-44c5-a6cb-393780409bb1/Catatan_tensi_dan_aktivitas_harian_Preprocessed.xlsx")

COL_PAGI_TIME = "3. Pukul berapa Anda mengukur tekanan darah pagi ini?"
COL_MALAM_TIME = "10. Pukul berapa Anda mengukur tekanan darah malam ini?"
COL_OBAT = "26. Jika Anda menggunakan obat yang diresepkan untuk tekanan darah, apakah Anda minum obat sesuai petunjuk hari ini?"


def format_hhmm(val):
    """Hapus detik pada nilai waktu sehingga hanya tampil jam dan menit (HH:MM)."""
    if pd.isnull(val):
        return val
    if hasattr(val, "strftime"):
        return val.strftime("%H:%M")
    parts = str(val).strip().split(":")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}"
    return str(val).strip()


def normalize_obat_yes_no(val):
    """Ubah jawaban kepatuhan obat menjadi hanya 'Ya' atau 'Tidak'."""
    if pd.isnull(val):
        return val
    return "Ya" if str(val).strip().lower() == "ya" else "Tidak"


def main():
    df = pd.read_excel(INPUT_PATH, sheet_name=0)

    # 1. Normalisasi format waktu pagi & malam (tanpa detik)
    for col in (COL_PAGI_TIME, COL_MALAM_TIME):
        if col in df.columns:
            df[col] = df[col].apply(format_hhmm)

    # 2. Penyederhanaan jawaban obat menjadi Ya / Tidak saja
    med_col = next((c for c in df.columns if "minum obat sesuai petunjuk" in c.lower()), COL_OBAT)
    if med_col in df.columns:
        df[med_col] = df[med_col].apply(normalize_obat_yes_no)

    df.to_excel(OUTPUT_PATH, sheet_name="Form Responses ", index=False)

    print("✓ Preprocessing selesai:", OUTPUT_PATH)
    print("  Contoh waktu pagi  :", df[COL_PAGI_TIME].dropna().head(5).tolist())
    print("  Contoh waktu malam :", df[COL_MALAM_TIME].dropna().head(5).tolist())
    print("  Distribusi obat    :", df[med_col].value_counts(dropna=False).to_dict())


if __name__ == "__main__":
    main()

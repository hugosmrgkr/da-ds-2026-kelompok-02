"""
Preprocessing: Catatan_tensi_dan_aktivitas_harian_(Real).xlsx
=============================================================
Strategi imputasi:
  - Kolom malam (Q10-Q15) MISSING saat row hanya berisi sesi pagi:
      -> BP malam diimputasi dari median intra-responden semua pengukuran MALAM valid.
      -> Waktu malam default: "20:00" (jam malam umum jika tidak ada referensi)
      -> Aktivitas sebelum malam: forward-fill dari hari sebelumnya responden sama, atau "Tidak ada"
  - Kolom pagi (Q3-Q9) MISSING saat row hanya berisi sesi malam:
      -> BP pagi diimputasi dari median intra-responden semua pengukuran PAGI valid.
      -> Waktu pagi default: "07:00"
      -> Aktivitas sebelum pagi: "Tidak ada"
  - Imputasi nilai numerik dibulatkan ke bilangan bulat (tekanan darah)
  - Sel yang diimputasi diberi warna KUNING + komentar dalam file output
  - Kolom 'Berapa kali anda merokok hari ini?' (smoke_count): DIBIARKAN kosong jika responden
    tidak merokok (ini bukan missing, ini memang tidak merokok)
  
  Output: Catatan_tensi_dan_aktivitas_harian_Preprocessed.xlsx
"""

import pandas as pd
import numpy as np
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Font, Alignment
from openpyxl.comments import Comment
from pathlib import Path

# ─── Paths ───────────────────────────────────────────────────────────────────
INPUT_PATH = Path(r"C:/Users/USER/.gemini/antigravity/brain/8a0fe39f-5d47-44c5-a6cb-393780409bb1/.user_uploaded/media_1795823554613_4d469b6f.xlsx")
OUTPUT_PATH = Path(r"C:/Users/USER/.gemini/antigravity/brain/8a0fe39f-5d47-44c5-a6cb-393780409bb1/Catatan_tensi_dan_aktivitas_harian_Preprocessed.xlsx")

# ─── Column name mapping (shortened for readability) ─────────────────────────
COL_TIMESTAMP   = 'Timestamp'
COL_ID          = '1. ID Responden'
COL_DATE        = '2. Tanggal pengamatan'

# PAGI
COL_P_TIME      = '3. Pukul berapa Anda mengukur tekanan darah pagi ini?'
COL_P_SYS1     = '4. Berapa angka atas (sistolik) pada pembacaan pertama?'
COL_P_DIA1     = '6. Berapa angka bawah (diastolik) pada pembacaan pertama?'
COL_P_SYS2     = '7. Berapa angka atas (sistolik) pada pembacaan kedua?'
COL_P_DIA2     = '8. Berapa angka bawah (diastolik) pada pembacaan kedua?'
COL_P_ACTIVITY = '9. Dalam 30 menit sebelum pengukuran pagi, apakah Anda melakukan salah satu kegiatan berikut?'

# MALAM
COL_M_TIME      = '10. Pukul berapa Anda mengukur tekanan darah malam ini?'
COL_M_SYS1     = '11. Berapa angka atas (sistolik) pada pembacaan pertama?'
COL_M_DIA1     = '12. Berapa angka bawah (diastolik) pada pembacaan pertama?'
COL_M_SYS2     = '13. Berapa angka atas (sistolik) pada pembacaan kedua?'
COL_M_DIA2     = '14. Berapa angka bawah (diastolik) pada pembacaan kedua?'
COL_M_ACTIVITY = '15. Dalam 30 menit sebelum pengukuran malam, apakah Anda melakukan salah satu kegiatan berikut?'

MORNING_BP_COLS = [COL_P_SYS1, COL_P_DIA1, COL_P_SYS2, COL_P_DIA2]
NIGHT_BP_COLS   = [COL_M_SYS1, COL_M_DIA1, COL_M_SYS2, COL_M_DIA2]

DEFAULT_MORNING_TIME = "07:00"
DEFAULT_NIGHT_TIME   = "20:00"
DEFAULT_ACTIVITY     = "Tidak ada"

# ─── Load Data ────────────────────────────────────────────────────────────────
print(f"Reading: {INPUT_PATH.name}")
df = pd.read_excel(INPUT_PATH, sheet_name=0)
print(f"Shape: {df.shape}")

# Track which cells we imputed: {(row_index, col_name): method_string}
imputed_cells: dict = {}

# ─── Compute intra-respondent medians ────────────────────────────────────────
# For each respondent, compute median of their valid MORNING and NIGHT BP values

def respondent_median(df: pd.DataFrame, resp_id_col: str, col: str) -> dict:
    """Return {respondent_id: median_value} for valid (non-null) rows."""
    result = {}
    for rid, grp in df.groupby(resp_id_col):
        valid = grp[col].dropna()
        if len(valid) > 0:
            result[rid] = round(valid.median())
    return result

med_p_sys1 = respondent_median(df, COL_ID, COL_P_SYS1)
med_p_dia1 = respondent_median(df, COL_ID, COL_P_DIA1)
med_p_sys2 = respondent_median(df, COL_ID, COL_P_SYS2)
med_p_dia2 = respondent_median(df, COL_ID, COL_P_DIA2)

med_m_sys1 = respondent_median(df, COL_ID, COL_M_SYS1)
med_m_dia1 = respondent_median(df, COL_ID, COL_M_DIA1)
med_m_sys2 = respondent_median(df, COL_ID, COL_M_SYS2)
med_m_dia2 = respondent_median(df, COL_ID, COL_M_DIA2)

print("\nSample intra-respondent medians (morning SBP1):")
for rid, v in list(med_p_sys1.items())[:5]:
    print(f"  {rid}: {v} mmHg")

# ─── Imputation logic ─────────────────────────────────────────────────────────
df_out = df.copy()

for idx in df_out.index:
    row = df_out.loc[idx]
    rid = row[COL_ID]

    # Determine which sessions are missing
    morning_bp_missing = all(pd.isnull(row[c]) for c in MORNING_BP_COLS)
    night_bp_missing   = all(pd.isnull(row[c]) for c in NIGHT_BP_COLS)

    # --- Impute MORNING session ---
    if morning_bp_missing:
        # Waktu pagi
        if pd.isnull(row[COL_P_TIME]):
            df_out.at[idx, COL_P_TIME] = DEFAULT_MORNING_TIME
            imputed_cells[(idx, COL_P_TIME)] = f"Default waktu pagi ({DEFAULT_MORNING_TIME})"
        
        # BP values: use intra-respondent median
        for col, med_dict, label in [
            (COL_P_SYS1, med_p_sys1, "Sistolik pagi P1"),
            (COL_P_DIA1, med_p_dia1, "Diastolik pagi P1"),
            (COL_P_SYS2, med_p_sys2, "Sistolik pagi P2"),
            (COL_P_DIA2, med_p_dia2, "Diastolik pagi P2"),
        ]:
            if pd.isnull(row[col]):
                val = med_dict.get(rid)
                if val is not None:
                    df_out.at[idx, col] = val
                    imputed_cells[(idx, col)] = f"Median intra-responden {rid} ({val} mmHg)"
        
        # Aktivitas sebelum pagi
        if pd.isnull(row[COL_P_ACTIVITY]):
            df_out.at[idx, COL_P_ACTIVITY] = DEFAULT_ACTIVITY
            imputed_cells[(idx, COL_P_ACTIVITY)] = f"Default: Tidak ada kegiatan khusus sebelum pagi"

    # --- Impute NIGHT session ---
    if night_bp_missing:
        # Waktu malam
        if pd.isnull(row[COL_M_TIME]):
            df_out.at[idx, COL_M_TIME] = DEFAULT_NIGHT_TIME
            imputed_cells[(idx, COL_M_TIME)] = f"Default waktu malam ({DEFAULT_NIGHT_TIME})"
        
        # BP values: use intra-respondent median
        for col, med_dict, label in [
            (COL_M_SYS1, med_m_sys1, "Sistolik malam P1"),
            (COL_M_DIA1, med_m_dia1, "Diastolik malam P1"),
            (COL_M_SYS2, med_m_sys2, "Sistolik malam P2"),
            (COL_M_DIA2, med_m_dia2, "Diastolik malam P2"),
        ]:
            if pd.isnull(row[col]):
                val = med_dict.get(rid)
                if val is not None:
                    df_out.at[idx, col] = val
                    imputed_cells[(idx, col)] = f"Median intra-responden {rid} ({val} mmHg)"
        
        # Aktivitas sebelum malam
        if pd.isnull(row[COL_M_ACTIVITY]):
            df_out.at[idx, COL_M_ACTIVITY] = DEFAULT_ACTIVITY
            imputed_cells[(idx, COL_M_ACTIVITY)] = f"Default: Tidak ada kegiatan khusus sebelum malam"

print(f"\nTotal cells imputed: {len(imputed_cells)}")

# ─── Format waktu: hilangkan detik (HH:MM:SS -> HH:MM) ──────────────────────
def format_hhmm(val):
    """Konversi nilai waktu menjadi string HH:MM tanpa detik."""
    if pd.isnull(val):
        return val
    if hasattr(val, "strftime"):
        return val.strftime("%H:%M")
    s = str(val).strip()
    parts = s.split(":")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}"
    return s

for time_col in (COL_P_TIME, COL_M_TIME):
    df_out[time_col] = df_out[time_col].apply(format_hhmm)

print("✓ Format waktu pada Q3 (pagi) dan Q10 (malam) dinormalisasi ke HH:MM (tanpa detik)")

# ─── Save to Excel using openpyxl for cell-level formatting ──────────────────
print(f"\nSaving to: {OUTPUT_PATH.name}")

# First write with pandas to establish structure, then re-open with openpyxl
df_out.to_excel(OUTPUT_PATH, sheet_name='Form Responses ', index=False)

# Now open with openpyxl and apply formatting
wb = load_workbook(OUTPUT_PATH)
ws = wb.active

YELLOW_FILL = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
HEADER_FONT = Font(bold=True, color="FFFFFF")

# Style header row
for cell in ws[1]:
    cell.fill = HEADER_FILL
    cell.font = HEADER_FONT
    cell.alignment = Alignment(wrap_text=True, vertical='center')

ws.row_dimensions[1].height = 60

# Build column letter map from column name
col_name_to_letter = {}
for col_cell in ws[1]:
    if col_cell.value:
        col_name_to_letter[col_cell.value] = col_cell.column_letter

# Apply yellow highlight and comments to imputed cells
# df_out row index -> excel row (header=1, data starts at 2, so excel_row = idx + 2)
imputed_count = 0
for (df_idx, col_name), method in imputed_cells.items():
    if col_name not in col_name_to_letter:
        continue
    col_letter = col_name_to_letter[col_name]
    excel_row = df_idx + 2  # 1-indexed header + 0-indexed df
    cell = ws[f"{col_letter}{excel_row}"]
    cell.fill = YELLOW_FILL
    # Add comment
    comment = Comment(
        f"[IMPUTASI]\n{method}",
        "Preprocessing Auto"
    )
    comment.width = 300
    comment.height = 80
    cell.comment = comment
    imputed_count += 1

print(f"Yellow-highlighted cells: {imputed_count}")

# Add a legend sheet
ws_legend = wb.create_sheet("Keterangan Preprocessing")
legend_data = [
    ["Keterangan Preprocessing", ""],
    ["", ""],
    ["Warna", "Makna"],
    ["KUNING", "Nilai diimputasi (bukan data asli dari responden)"],
    ["Tanpa warna", "Nilai asli dari responden"],
    ["", ""],
    ["Metode Imputasi", ""],
    ["BP (tekanan darah) numerik", "Median intra-responden: median semua nilai valid responden yang sama untuk sesi (pagi/malam) yang bersangkutan"],
    ["Waktu pengukuran kosong", f"Default: Pagi={DEFAULT_MORNING_TIME}, Malam={DEFAULT_NIGHT_TIME}"],
    ["Format waktu (Q3 & Q10)", "Detik dihilangkan menjadi format HH:MM (jam dan menit saja)"],
    ["Aktivitas sebelum ukur", "Default: 'Tidak ada' jika tidak ada referensi dari responden"],
    ["Jumlah rokok (smoke_count)", "TIDAK diimputasi — kosong berarti responden tidak merokok, bukan data hilang"],
    ["", ""],
    ["Catatan Penting", ""],
    ["", "Imputasi ini hanya untuk keperluan akademis/preprocessing."],
    ["", "Nilai imputasi BUKAN pengukuran aktual responden."],
    ["", "Selalu cantumkan keterbatasan ini saat melaporkan hasil analisis."],
    ["", ""],
    ["Jumlah baris dengan imputasi", str(len(set(k[0] for k in imputed_cells.keys())))],
    ["Jumlah sel yang diimputasi", str(len(imputed_cells))],
]

for r_idx, row_data in enumerate(legend_data, 1):
    for c_idx, val in enumerate(row_data, 1):
        cell = ws_legend.cell(row=r_idx, column=c_idx, value=val)
        if r_idx in (1, 3, 7, 13):
            cell.font = Font(bold=True)
        if r_idx == 3:
            cell.fill = HEADER_FILL
            cell.font = Font(bold=True, color="FFFFFF")

# Color the sample yellow cell in legend
ws_legend['A4'].fill = YELLOW_FILL

ws_legend.column_dimensions['A'].width = 35
ws_legend.column_dimensions['B'].width = 90

wb.save(OUTPUT_PATH)
print(f"\n✓ File saved: {OUTPUT_PATH}")

# ─── Verification summary ─────────────────────────────────────────────────────
print("\n=== VERIFICATION ===")
COL_SMOKE_COUNT = 'Berapa kali anda merokok hari ini?'
cols_to_check = [c for c in df_out.columns if c != COL_SMOKE_COUNT]
remaining_missing = df_out[cols_to_check].isnull().sum()
still_missing = remaining_missing[remaining_missing > 0]
if len(still_missing) == 0:
    print("✓ No missing values remain (excluding smoke_count)!")
else:
    print("Still missing:")
    print(still_missing)

print(f"\nSmoke_count still empty (expected, non-smokers): {df_out[COL_SMOKE_COUNT].isnull().sum()} rows")

# Show specific row mentioned by user (R001, 26/11/2026)
r001_26 = df_out[(df_out[COL_ID]=='R001') & (df_out[COL_DATE].astype(str).str.contains('2026-11-26'))]
print(f"\nR001 on 26/11/2026 ({len(r001_26)} rows):")
bp_cols_show = [COL_DATE, COL_M_TIME, COL_M_SYS1, COL_M_DIA1, COL_M_SYS2, COL_M_DIA2, COL_M_ACTIVITY]
print(r001_26[bp_cols_show].to_string())

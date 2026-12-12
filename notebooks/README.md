# Notebook penelitian Toba Health Insight

Tiga notebook final adalah acuan penelitian. Salinan di folder ini digunakan
untuk peninjauan kode. Jalankan notebook penelitian lokal dengan urutan ini:

1. `data_preprocessing_toba_health_insight_final.ipynb` membaca
   `catatan_harian.csv` dan `form_awal.csv`. Notebook menghasilkan
   `hasil_preprocessing_final.csv`, `laporan_kualitas_per_baris.csv`, dan
   `status_data_preparation.json`.
2. `data_eda_toba_health_insight_final.ipynb` membaca dataset final dan
   berkas pendukung dari batch yang sama untuk analisis eksploratif.
3. `data_modeling_toba_health_insight_final.ipynb` membaca batch yang
   sama untuk seleksi dan evaluasi model serta menyimpan artefak di
   `hasil_modeling_h7/`.

Notebook memakai `Path.cwd()`. Buka salinan privat dari
`data/private/notebook_work/` di VS Code atau Jupyter, pilih kernel Python
yang sesuai, dan pastikan direktori kerja kernel adalah
`data/private/notebook_work/` sebelum menjalankan cell. Jika batch sudah
tersedia, gunakan dry-run ETL untuk memeriksanya. Menjalankan ulang notebook
preprocessing dapat membuat batch dan output baru.

Simpan data, grafik per individu, prediksi, laporan kualitas, dan model
Joblib dalam folder privat tersebut. Berkas final di folder publik
`notebooks/` harus tetap identik dengan salinan privat yang bebas output.
Lihat [panduan ETL](../README.md#data-penelitian-dan-etl-aktual) untuk
memuat batch yang sudah selesai.

## Notebook dan laporan historis

**Minggu 10:** `05_tuning_model_minggu10.ipynb` menjalankan grid terbatas Random Forest
dan HistGradientBoosting, dengan LR/naif pembanding. Hasil sintetis ditulis terpisah
ke `models/tuning_week10/` dan `reports/week10_tuning/`; laporan metode ada di
`docs/WEEK10_TUNING_REPORT.md`. Untuk target regresi gunakan MAE/RMSE/R2;
ROC-AUC/F1/recall pada daftar umum di atas hanya relevan untuk tugas klasifikasi.
Inner CV memisahkan ID tetapi tidak waktu; test historis bukan holdout baru.

**Evaluasi Minggu 10:** `06_evaluasi_error_minggu10.ipynb` membaca prediksi tuning
terverifikasi tanpa training ulang. Output: tabel metrik/bias, error per ID, error
terbesar dan grafik di `reports/week10_evaluation/`; laporan di
`docs/WEEK10_EVALUATION_REPORT.md`. Model card tuning diperbarui, sedangkan model
serving tetap sama. Satu origin per ID tidak cukup untuk menilai kestabilan individu.

**P2-01:** `04_perbandingan_model_regresi.ipynb` membandingkan baseline naif, Linear Regression, Random Forest dan HistGradientBoosting pada target `future_7d_mean_sbp` (DATA SINTETIS; target belum disetujui dosen). Notebook 01-03 tidak diubah. Artefak ditulis ke `models/experiments/` dan `reports/p2_model_comparison/`.

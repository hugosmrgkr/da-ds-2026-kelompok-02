# Release demo CP4 — DATA SINTETIS / SIMULASI

Release ini dibangun ulang dari dua CSV `data/sample/` memakai preprocessing proyek saat ini. Manifest dan hash baru berasal dari eksekusi, bukan penyesuaian fingerprint secara manual. Artefak historis pada direktori induk tetap dipertahankan.

Target demo legacy adalah rerata SBP tujuh hari berikutnya dengan histori tujuh hari. Target aktual CP4 berbeda: empat nilai SBP/DBP pagi/malam tepat pada D+7 dengan histori tiga hari. Jangan gunakan artefak demo ini untuk data aktual.

- Baseline run: `037e950922ad8b2d9375`
- Comparison run: `be122aa84b2013758760`
- Batch: `5b550b685289dae94f7b3806e48342ca6e9f6609d4925df514ad76104544465e`
- Metode terpilih: Linear Regression

Skor lengkap dan pemilihan berdasarkan validation tersedia dalam `release.json` dan `experiments/comparison_metrics.json`. R² bukan persentase akurasi klinis. Hasil sintetis tidak membuktikan performa pada responden aktual.

Reproduksi dari root: `python scripts/generate_demo_release.py --output-dir models/demo_reproduced`. Gunakan versi dependency pada `backend/requirements-demo.txt`; arahkan `MODEL_DIR` ke release yang dipilih.

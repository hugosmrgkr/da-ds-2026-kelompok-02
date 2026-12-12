# CP4 Anggota 2 — Model H+7

Layanan internal `cp4-h7-v1` menggunakan model penelitian yang sudah dilatih.
Baseline integrasi adalah `main` setelah PR #26 (`5a64de4`).

## Antarmuka untuk Anggota 3 dan 4

| Fungsi | Masukan dan keluaran |
| --- | --- |
| `load_h7_release(run_dir, *, trusted_root, expected_manifest_sha256)` | Memuat satu run yang disetujui operator. Simpan objek hasil pada aplikasi dan gunakan kembali untuk setiap request. Kesalahan konfigurasi atau artefak menghasilkan `H7ReleaseError.code`. |
| `eligibility_h7(snapshot, respondent_id, origin_date, release)` | Status kelayakan dan tanggal tanpa menjalankan model. |
| `predict_h7(snapshot, respondent_id, origin_date, release)` | Empat target dalam mmHg dan kategori `Pagi` dan `Malam` untuk satu titik D+7. |
| `evaluation_h7(snapshot, release)` | Tabel agregat dari satu run dan hanya untuk snapshot aktual yang cocok. |

`snapshot` berasal dari `read_notebook_snapshot(db)` milik Anggota 1. Lakukan
otorisasi sebelum membaca atau meminta data responden. Jalur H+7 memakai
`run_id` dataset serta hash hasil preprocessing, profil, dan kualitas.
`release=None` menunjukkan release belum tersedia.

`origin_date` menerima tanggal kalender `YYYY-MM-DD`, objek `date`, atau
`None` untuk tanggal pengamatan paling akhir di snapshot. Cutoff berasal
dari D+1 pukul 00.00 WIB. Observasi D−2, D−1 dan D harus ada, tanpa konflik
waktu, dengan dua pembacaan valid per rata-rata sesi. Waktu pengiriman
harus lebih awal dari cutoff. Usia profil dipakai jika profil sudah dikirim
sebelum cutoff. ID harus memiliki label historis yang tersedia ketika model
operasional di-fit. Release hanya melayani cutoff yang tercatat pada
manifest. Prediksi historis dan batch berikutnya memerlukan release yang sesuai.

Urutan target adalah `morning_sbp_avg`, `morning_dbp_avg`, `evening_sbp_avg`,
`evening_dbp_avg`. Pipeline menerima 25 kolom berurutan. Model Ridge BP
historis memilih delapan kolom tekanan darah dari frame tersebut. Prediksi
tidak melakukan fit ataupun training. Kategori menggunakan nilai sebelum
pembulatan dan merupakan referensi penelitian. Field `label`,
`isolated_systolic`, dan `low_value` tersedia per sesi. Usia tidak diketahui
dan usia di bawah 18 tahun memiliki status kategori tersendiri.

| Kondisi | Kode domain |
| --- | --- |
| Jalur aktual atau provenance belum siap | `SOURCE_NOT_ACTUAL`, `PROVENANCE_UNAVAILABLE`, `INVALID_SNAPSHOT` |
| Release belum siap atau batch berbeda | `MODEL_UNAVAILABLE`, `BATCH_MISMATCH` |
| Tanggal atau responden tidak valid | `INVALID_INPUT`, `UNKNOWN_RESPONDENT`, `UNKNOWN_TO_MODEL` |
| Cutoff di luar release | `ORIGIN_BEFORE_MODEL_CUTOFF`, `ORIGIN_NOT_VERIFIED` |
| Jendela tiga hari gagal | `HISTORY_GAP`, `TIMESTAMP_CONFLICT`, `LATE_SUBMISSION`, `INVALID_HISTORY_BP` |
| Model gagal atau hasil tidak logis | `MODEL_PREDICTION_FAILED`, `INVALID_MODEL_OUTPUT` |

Respons prediksi yang tidak tersedia memiliki `prediction=null` dan
`category=null`. `eligible=true` bisa tetap muncul apabila riwayat memenuhi
syarat tetapi model gagal. Anggota 3 memetakan kode ke HTTP dan menentukan
field yang boleh dikirim sesuai peran. Aplikasi dapat menyajikan status
umum tanpa mengungkap path, rincian loader atau identitas responden.

Evaluasi menyediakan `validation_ranking`, `validation_groups`, `test_summary`,
`test_per_target`, `coverage` (split temporal, denominator, forecast),
`category_summary`, dan `category_confusion`. Validation dipakai untuk
seleksi. Testing adalah evaluasi retrospektif atas metode yang tercatat.
Macro MAE dan RMSE dalam mmHg. Macro R² adalah koefisien determinasi
rata-rata antar target.

## Konfigurasi privat dan lingkungan uji

Ambil path run, path direktori privat yang diizinkan, dan SHA-256
`status_modeling.json` dari operator yang mengonfirmasi asal run.
Memilih path dan pin hash adalah bagian dari proses persetujuan release.
Jangan mengambil path dari query HTTP atau menghitung pin dari unggahan pengguna.
Joblib menjalankan deserialisasi Python. Hash membuktikan integritas terhadap
pin yang dipercaya. Loader memverifikasi manifest, setiap file yang terdaftar,
kecocokan versi, dan kontrak model. Byte model yang diverifikasi adalah byte
yang dimuat. Gunakan satu instance release per konfigurasi yang telah disetujui.

Manifest run penelitian mencatat Python packages `numpy==2.1.3`,
`pandas==2.2.3`, dan `scikit-learn==1.6.1`. Pin lingkungan serving aktual
bersama Anggota 3. Model, CSV privat, manifest aktual, backup dan konfigurasi
lokal tetap berada di penyimpanan privat.

Tes sintetis dari root repo:

```powershell
python -m pytest backend/tests/test_h7_registry.py backend/tests/test_prediction_h7.py backend/tests/test_bp_reference.py -q
```

Tes parity privat memerlukan PostgreSQL uji disposable lokal
`toba_cp2_test` melalui `NOTEBOOK_ETL_TEST_DATABASE_URL`, Python dengan
versi yang cocok, dan pengaturan `H7_PRIVATE_PARITY=1`, `H7_PRIVATE_RUN_DIR`,
`H7_PRIVATE_TRUSTED_ROOT`, `H7_PRIVATE_MANIFEST_SHA256`, serta
`H7_PRIVATE_BATCH_DIR`. Jalankan hanya dengan persetujuan pemilik data.
Tes memakai schema sementara yang di-rollback setelah selesai.

```powershell
python -m pytest backend/tests/test_prediction_h7.py::test_private_forecast_parity_against_final_export -q --tb=no
```

## Hasil pengujian lokal

- Audit gabungan H+7, snapshot, analitik, ETL, dan parity privat
  menghasilkan 81 tes lulus. Audit terarah setelah penambahan cek urutan
  transformer menghasilkan 34 tes lulus. NumPy memperingatkan adanya
  irisan kosong pada tes snapshot dan analitik di suite gabungan.
- Parity aktual PostgreSQL terisolasi lulus dengan batch 798 catatan,
  19 responden, dan 42 tanggal. Seluruh prediksi dari 2 responden yang layak
  cocok dengan ekspor notebook pada toleransi relatif dan absolut `1e-10`.
  Tanggal origin, tanggal target, label serta kedua penanda kategori juga cocok.
- Audit lanjutan membandingkan seluruh 25 kolom masukan pada pasangan
  historis pertama dan terakhir per responden yang memiliki pasangan label.
  Tes loader mencakup penolakan nilai metrik yang keliru dan urutan seleksi
  kolom transformer yang berbeda dari notebook.
- Run memuat 18 kandidat ML dan 2 baseline pada validation, dan 5 metode
  pada testing. Ridge alpha=100 BP historis terpilih lewat validation dengan
  macro MAE 4,459 mmHg. Pada testing retrospektif, 53 dari 133 catatan
  target masuk evaluasi. Ridge menghasilkan macro MAE 3,228 mmHg,
  macro RMSE 4,202 mmHg, dan macro R² 0,854. Macro MAE Mean3 adalah
  3,138 mmHg pada testing yang sama. Angka berikutnya dibaca dari run yang
  diverifikasi saat layanan digunakan.
- Regresi registry, histori, evaluasi lama dan API P2 menghasilkan 71 lulus
  dan 4 gagal. Keempat kegagalan direproduksi pada tree `5a64de4` sebelum
  perubahan H+7, dengan dua perbedaan batch dan dua perbedaan fingerprint
  eksperimen Week 10.
- Integrasi endpoint, kontrol akses, dan konfigurasi deployment ada pada
  serah terima Anggota 3. Aktivasi warehouse utama membutuhkan keputusan
  terpisah. Kesiapan publikasi GitHub tetap ditentukan pemilik repo.

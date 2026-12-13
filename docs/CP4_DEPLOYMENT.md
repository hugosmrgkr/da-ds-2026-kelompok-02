# CP4 Deployment, Testing dan Serah Terima Backend

## 1. Informasi Pekerjaan

- Proyek: Toba Health Insight
- Penanggung jawab: Kasih (Anggota 3)
- Peran: Backend API, Security & Deployment
- Branch: cp4/anggota-3
- Baseline: 3259ad2
- Tanggal pengujian: 13 Desember 2026
- Status: READY FOR LOCAL REVIEW
- Status publikasi: BLOCKED sampai gate keamanan terpenuhi

Dokumen ini mencatat implementasi backend CP4, konfigurasi deployment,
hasil pengujian, keterbatasan, dan petunjuk integrasi frontend.

## 2. Pembagian Tanggung Jawab

| Anggota | Tanggung jawab |
| --- | --- |
| Ruben (A1) | Data validation, warehouse, snapshot dan analytics |
| Naheson (A2) | Machine learning, eligibility, prediksi dan evaluasi H+7 |
| Kasih (A3) | Backend API, security, testing dan deployment |
| Aldi (A4) | Frontend, visualization dan storytelling |

Backend menggunakan layanan A1 dan A2 tanpa mengulang preprocessing,
feature engineering, training model, atau perhitungan statistik penelitian.

## 3. Ringkasan Implementasi

### A3.1 - Kontrak API

- Menyusun kontrak integrasi data, model dan API CP4.
- Memisahkan jalur synthetic dan actual.
- Mendefinisikan endpoint prediksi dan evaluasi H+7.
- Mendokumentasikan format respons, unit dan kebijakan akses.
- Persetujuan final kontrak bersama tim masih diperlukan.

### A3.2 - Security

- Data aktual tidak dapat diakses hanya dengan mengaktifkan
  ALLOW_ACTUAL_DATA_VIEW.
- Akses aktual membutuhkan autentikasi token dan role admin.
- Viewer tidak memiliki akses ke data aktual secara default.
- AUTH_MODE=off tidak membuka akses data aktual.
- Error tidak menampilkan informasi penelitian yang sensitif.
- Kebijakan cache, CORS dan rate limiting tetap dipertahankan.

### A3.3 - Integrasi API

- Integrasi snapshot warehouse dan analytics A1.
- Integrasi eligibility, prediction dan evaluation H+7 dari A2.
- Readiness berdasarkan histori tiga hari berturut-turut.
- Pemeriksaan provenance dan kompatibilitas release model.
- Tidak menggunakan hasil synthetic sebagai pengganti actual.
- Ekspor aktual dibatasi untuk admin.

### A3.4 - Deployment

- Menyiapkan lingkungan Docker CP4 terisolasi.
- Menetapkan versi dependency model H+7.
- Menyiapkan konfigurasi mount model privat read-only.
- Melaksanakan build dan smoke test PostgreSQL.
- Mempertahankan konfigurasi Docker utama.

### A3.5 - Testing

- Pengujian backend keseluruhan.
- Perbandingan kegagalan dengan baseline.
- Penyesuaian empat tes keamanan terhadap kontrak CP4.
- Pengujian notebook warehouse pada PostgreSQL terisolasi.
- Pengujian end-to-end dari warehouse hingga HTTP response.

## 4. Konfigurasi Deployment

### 4.1 Dependency H+7

| Library | Versi | Hasil pemeriksaan Docker |
| --- | --- | --- |
| NumPy | 2.1.3 | Sesuai |
| Pandas | 2.2.3 | Sesuai |
| Scikit-learn | 1.6.1 | Sesuai |

Dependency tersebut dikonfigurasi melalui
backend/requirements-h7.txt.

Versi library telah diperiksa langsung dalam container CP4.
Kompatibilitas inferensi terhadap release model privat masih harus diuji.

### 4.2 File deployment CP4

| File | Fungsi |
| --- | --- |
| backend/requirements-h7.txt | Dependency serving H+7 |
| backend/Dockerfile.cp4 | Build image backend CP4 |
| backend/Dockerfile.cp4.dockerignore | Pembatasan build context |
| compose.cp4-smoke.yaml | Backend dan database pengujian terisolasi |
| compose.cp4-h7.yaml | Overlay konfigurasi model privat |

Konfigurasi Docker utama tidak diganti karena lingkungan existing
masih digunakan untuk pengembangan proyek.

### 4.3 Lingkungan pengujian

| Komponen | Konfigurasi |
| --- | --- |
| Docker project | toba-cp4-smoke |
| Backend | 127.0.0.1:8081 |
| Database | PostgreSQL 16 |
| Nama database | toba_cp4_smoke |
| Auth mode | off |
| Actual data access | false |
| Import | false |

Database pengujian tidak menggunakan warehouse utama.

## 5. Runbook Development

### 5.1 Development smoke test

Jalankan dari root repository.

```powershell
docker compose -p toba-cp4-smoke --env-file .env.example -f compose.cp4-smoke.yaml config --quiet

docker compose -p toba-cp4-smoke --env-file .env.example -f compose.cp4-smoke.yaml build backend

docker compose -p toba-cp4-smoke --env-file .env.example -f compose.cp4-smoke.yaml up -d --wait
```

Periksa kesehatan backend:

```powershell
Invoke-RestMethod http://127.0.0.1:8081/api/health
```

Periksa metadata:

```powershell
Invoke-RestMethod http://127.0.0.1:8081/api/meta
```

Periksa dependency:

```powershell
docker exec toba-cp4-smoke-backend-1 python -c "import numpy,pandas,sklearn; print(numpy.__version__,pandas.__version__,sklearn.__version__)"
```

Lingkungan smoke test dimulai dengan warehouse kosong.
Tidak ada pengisian data aktual atau synthetic secara otomatis.

Untuk menjalankan demo synthetic, gunakan alur pengisian data demo
existing yang sudah direview, dengan target database terisolasi.
Jangan menjalankan import terhadap warehouse utama.

Hentikan lingkungan pengujian setelah selesai:

```powershell
docker compose -p toba-cp4-smoke -f compose.cp4-smoke.yaml stop
```

Jangan menggunakan docker compose down -v atau docker system prune
untuk membersihkan lingkungan pengujian.

### 5.2 Konfigurasi actual H+7

Konfigurasi model aktual menggunakan compose.cp4-h7.yaml
sebagai overlay terhadap compose.cp4-smoke.yaml.

Variabel yang harus disediakan oleh operator:

| Variabel | Keterangan |
| --- | --- |
| CP4_H7_VIEWER_HASH | SHA-256 token viewer |
| CP4_H7_ADMIN_HASH | SHA-256 token admin |
| CP4_H7_ALLOW_ACTUAL | Izin akses actual, default false |
| CP4_H7_MANIFEST_HASH | SHA-256 manifest release terverifikasi |
| CP4_H7_PRIVATE_RUN_DIR | Direktori release privat pada host |

Variabel tersebut diteruskan ke konfigurasi backend, termasuk
H7_RUN_DIR, H7_TRUSTED_ROOT dan H7_MANIFEST_SHA256.

Direktori model dipasang sebagai read-only.

Operator harus memastikan:

1. Direktori model berada di luar repository dan build context.
2. Release model berasal dari sumber tepercaya.
3. Manifest dan hash artefak telah diverifikasi.
4. Warehouse memiliki provenance yang sesuai dengan model.
5. Token admin dan viewer berbeda dan disimpan secara aman.
6. Pemilik data telah memberikan izin akses.

Setelah seluruh persyaratan dipenuhi, operator dapat memvalidasi
overlay menggunakan environment file privat di luar repository.

```powershell
docker compose -p toba-cp4-smoke --env-file "$privateEnvFile" -f compose.cp4-smoke.yaml -f compose.cp4-h7.yaml config --quiet
```

Variabel PowerShell privateEnvFile harus menunjuk file environment
privat yang telah disiapkan operator.

Aktivasi menggunakan up -d --wait hanya boleh dilakukan setelah
otorisasi, validasi release dan target database dikonfirmasi.

Overlay ini tidak mengimpor data aktual secara otomatis dan tidak
menghubungkan backend ke warehouse utama.

Status saat dokumentasi dibuat: aktivasi release aktual belum diuji.

### 5.3 Deployment publik

Deployment production belum divalidasi untuk jalur H+7 aktual.
compose.prod.yaml dan konfigurasi proxy existing tidak diubah.

Sebelum deployment publik:

- Review konfigurasi production bersama tim.
- Pastikan data aktual tidak tersedia melalui demo publik.
- Validasi keamanan proxy, log, cache, error dan token.
- Lakukan pengujian integrasi frontend dan backend.
- Selesaikan gate keamanan repository.

## 6. Smoke Test

| Pemeriksaan | Hasil |
| --- | --- |
| Compose smoke config | PASS |
| Build image CP4 | PASS |
| Backend container | Healthy |
| PostgreSQL container | Healthy |
| API health | ok |
| API version | 2.1.0 |
| Database engine | postgresql |
| source_kind | empty |
| warehouse_empty | true |
| participants | 0 |
| Versi dependency | Sesuai |
| Docker utama | Tetap berjalan |

Smoke test membuktikan backend dapat berjalan dengan PostgreSQL
terisolasi dan dependency yang ditetapkan.

Smoke test bukan bukti bahwa release model aktual telah berhasil dimuat.

## 7. Bukti Pengujian

### 7.1 Ringkasan hasil

| Pengujian | Pass | Fail | Skip |
| --- | ---: | ---: | ---: |
| Security A3.2 | 52 | 0 | 0 |
| Integrasi API A3.3 | 71 | 0 | 0 |
| Full suite sebelum penyesuaian | 487 | 18 | 21 |
| Baseline untuk 18 tes gagal | 4 | 14 | 0 |
| Full suite setelah penyesuaian | 491 | 14 | 21 |
| Tes terarah dengan PostgreSQL | 41 | 0 | 0 |
| End-to-end PostgreSQL | 1 | 0 | 0 |

Setiap baris adalah hasil pengujian tersendiri.
Jumlah PASS antarbaris tidak dijumlahkan karena terdapat tes
yang dijalankan lebih dari satu kali.

Full suite terakhir dilakukan sebelum penambahan
test_cp4_pg_e2e.py. Tes baru tersebut kemudian dijalankan
secara terpisah dan berhasil.

### 7.2 Perintah pengujian

Full backend suite:

```powershell
python -m pytest backend/tests -q --tb=no -ra
```

Environment full suite menggunakan SQLite terisolasi.
Tes khusus PostgreSQL notebook tidak dijalankan pada environment ini.

Pengujian terarah dengan PostgreSQL:

```powershell
python -m pytest backend/tests/test_notebook_etl.py backend/tests/test_notebook_read.py backend/tests/test_cp4_actual_api.py -q --tb=short -ra
```

Pengujian end-to-end:

```powershell
python -m pytest backend/tests/test_cp4_pg_e2e.py -q --tb=short -ra
```

PostgreSQL test menggunakan database disposable bernama
toba_cp2_test pada localhost port 55432.

Container PostgreSQL pengujian dibuat terpisah dari Docker utama.
Seluruh data pada pengujian tersebut merupakan fixture rekaan,
bukan data kesehatan responden penelitian.

### 7.3 Skenario yang diuji

- Warehouse kosong dan sumber synthetic.
- Actual menggunakan fixture pengujian.
- Autentikasi token dan pembatasan role.
- Actual access ketika AUTH_MODE=off.
- Perlindungan metadata aktual.
- Snapshot dan analytics dari PostgreSQL.
- Quality dan data readiness.
- Evaluasi ketika release model tidak tersedia.
- Penolakan prediksi tanpa release yang valid.
- Pembatasan ekspor aktual.
- Perlindungan data identitas pada respons.

### 7.4 Skipped tests dan warning

Pada full suite terdapat 21 skipped tests:

- 19 tes notebook yang membutuhkan PostgreSQL.
- 1 tes API v1 yang telah retired.
- 1 tes private H+7 parity yang bersifat opt-in.

Sebanyak 19 tes notebook tersebut kemudian berhasil dijalankan
dalam pengujian terarah PostgreSQL.

Private H+7 parity belum dijalankan.

Terdapat StarletteDeprecationWarning terkait penggunaan httpx
pada TestClient. Warning ini bukan kegagalan pengujian.

## 8. Audit Kegagalan Legacy

Perbandingan dilakukan menggunakan git worktree pada baseline
3259ad2 dengan interpreter Python dan environment uji yang sama.

Hasil:

- 18 kegagalan ditemukan sebelum penyesuaian tes.
- 14 kegagalan juga terjadi pada baseline.
- 4 kegagalan berkaitan dengan perubahan kontrak keamanan CP4.
- Setelah penyesuaian, keempat tes keamanan tersebut lulus.
- Seluruh 14 kegagalan yang tersisa cocok dengan baseline.

### 8.1 Data validation dan preprocessing

| Test ID | Masalah yang teramati |
| --- | --- |
| test_actual_sleep_is_not_inferred | Nilai None berbeda dari ekspektasi kategori tidur |
| test_kosong_nol_strip_tidak_menjadi_tidak_makan_buah[] | Missing berbeda dari ekspektasi Tidak |
| test_kosong_nol_strip_tidak_menjadi_tidak_makan_buah[-] | Missing berbeda dari ekspektasi Tidak |
| test_kosong_nol_strip_tidak_menjadi_tidak_makan_buah[nan] | Missing berbeda dari ekspektasi Tidak |
| test_kosong_nol_strip_tidak_menjadi_tidak_makan_buah[–] | Missing berbeda dari ekspektasi Tidak |
| test_data_aktual_hanya_dua_kategori_lewat_pipeline | Kategori None dan Ya berbeda dari ekspektasi |

Jumlah: 6 kegagalan.

Tindak lanjut: review bersama Ruben mengenai kontrak missing value,
kategori buah dan kategori tidur. Jangan mengubah hasil preprocessing
hanya agar cocok dengan ekspektasi tes lama.

### 8.2 Model dan evaluasi legacy

| Test ID | Masalah yang teramati |
| --- | --- |
| test_every_historical_test_origin_matches_artifact_and_exact_training_features | Histori atau fitur tidak memenuhi assertion artefak |
| test_authenticated_real_pipeline_keeps_role_boundaries_and_actual_guard[viewer] | HTTP 409 berbeda dari ekspektasi 200 |
| test_authenticated_real_pipeline_keeps_role_boundaries_and_actual_guard[admin] | HTTP 409 berbeda dari ekspektasi 200 |
| test_api_comparison_and_prediction_share_model_and_provenance | Batch warehouse berbeda |
| test_api_history_uses_selected_origin_and_same_id | Batch warehouse berbeda |
| test_real_artifact_evaluation_does_not_train_and_signs_are_consistent | Fingerprint data berbeda |
| test_tampered_prediction_values_fail_verified_metric_comparison | Pesan error tidak cocok dengan regex |

Jumlah: 7 kegagalan.

Tindak lanjut: review bersama Naheson terhadap artefak legacy,
fingerprint, provenance dan kompatibilitas model.

### 8.3 Quality gate

| Test ID | Masalah yang teramati |
| --- | --- |
| test_actual_quality_gate_blocks_unreviewed_issues | Pesan error tidak cocok dengan regex |

Jumlah: 1 kegagalan.

Tindak lanjut: review bersama Ruben terhadap quality gate dan
kontrak pesan error.

Catatan: daftar di atas merupakan gejala kegagalan yang
terkonfirmasi melalui baseline. Akar penyebab lengkap masih
memerlukan pemeriksaan traceback dan review pemilik modul.

Tidak ada tes legacy yang dihapus atau dinonaktifkan.

### 8.4 Penyesuaian tes keamanan CP4

Empat fungsi tes disesuaikan:

- test_actual_dataset_stays_restricted
- test_public_metadata_does_not_disclose_actual_source_name
- test_non_synthetic_source_blocks_prediction
- test_actual_source_does_not_expose_history

Penyesuaian dilakukan karena akses aktual tanpa autentikasi
sekarang harus ditolak dengan HTTP 401 dan AUTH_REQUIRED,
termasuk ketika ALLOW_ACTUAL_DATA_VIEW=true.

Assertion keamanan tetap memeriksa bahwa informasi sensitif
tidak tersedia dalam respons.

Keempat tes tersebut lulus pada full suite setelah penyesuaian.

## 9. Serah Terima API kepada Frontend

Dokumen schema utama:

- MODEL_INTEGRATION_CONTRACT.md
- CP4_DATA_ANALYTICS.md
- CP4_MODEL_SERVING.md

### 9.1 Endpoint

| Method | Endpoint | Kegunaan |
| --- | --- | --- |
| GET | /api/health | Kesehatan backend |
| GET | /api/meta | Metadata, sumber dan capabilities |
| GET | /api/analytics | Analitik |
| GET | /api/quality | Kualitas data |
| GET | /api/data-readiness | Kesiapan data dan prediksi |
| GET | /api/model/predict | Prediksi synthetic legacy |
| GET | /api/model/comparison | Evaluasi synthetic legacy |
| GET | /api/model/predict-h7 | Prediksi aktual H+7 |
| GET | /api/model/evaluation-h7 | Evaluasi aktual H+7 |
| GET | /api/data/export/{kind} | Ekspor data sesuai izin |

### 9.2 Contoh respons smoke test

Metadata berikut adalah proyeksi field yang telah diperiksa,
bukan keseluruhan schema endpoint.

```json
{
  "source_kind": "empty",
  "warehouse_empty": true,
  "participants": 0
}
```

Respons ini harus ditampilkan frontend sebagai empty state,
bukan sebagai hasil penelitian.

### 9.3 Contoh respons keamanan

Actual tanpa autentikasi:

HTTP 401

```json
{
  "detail": "Pesan penolakan akses yang aman",
  "error_code": "AUTH_REQUIRED"
}
```

Nilai detail di atas merupakan ilustrasi, bukan kutipan literal
dari respons server.

Frontend menggunakan error_code untuk menentukan perilaku UI,
bukan mencocokkan teks detail.

### 9.4 Penanganan HTTP status

| Status | Penanganan UI |
| --- | --- |
| 200 | Tampilkan data atau empty/unavailable state |
| 401 | Minta autentikasi kembali |
| 403 | Tampilkan akses ditolak |
| 404 | Tampilkan resource tidak ditemukan |
| 409 | Tampilkan ketidaktersediaan atau ketidakcocokan data/model |
| 422 | Tampilkan validasi input atau ketidaklayakan prediksi |
| 429 | Tampilkan batas request |
| 503 | Tampilkan layanan sementara tidak tersedia |

Detail error code mengikuti dokumen kontrak API dan hasil review tim.

### 9.5 Aturan integrasi frontend

- Baca source_kind sebelum menentukan tampilan.
- Gunakan capabilities dan available untuk menentukan fitur tersedia.
- Jangan memakai ID responden sebagai bukti otorisasi.
- Jangan menampilkan data aktual kepada viewer.
- Jangan menyimpan token pada source code frontend.
- Jangan mengganti data kosong dengan angka rekaan.
- Jangan mengganti hasil aktual dengan hasil synthetic.
- Jangan hardcode nilai evaluasi model.
- Jangan menganggap seluruh responden memenuhi eligibility.
- Tangani JSON null sebagai nilai tidak tersedia, bukan nol.
- Jangan menampilkan ID atau query sensitif pada log frontend.

### 9.6 Definisi prediksi H+7

Prediksi CP4 menggunakan histori tiga hari berturut-turut
dan menghasilkan empat estimasi tekanan darah pada tanggal D+7:

- SBP pagi
- DBP pagi
- SBP malam
- DBP malam

Satuan tekanan darah adalah mmHg.

H+7 bukan rata-rata tekanan darah tujuh hari ke depan.

Tanggal origin, cutoff, kelayakan dan kompatibilitas model
mengikuti layanan A2.

Prediksi merupakan hasil analisis penelitian, bukan diagnosis medis.

### 9.7 URL pengujian

- Backend CP4: http://127.0.0.1:8081
- Health: http://127.0.0.1:8081/api/health
- Metadata: http://127.0.0.1:8081/api/meta

URL tersebut merupakan alamat development lokal.
Backend dapat diakses setelah stack smoke test dijalankan.

Integrasi frontend terhadap branch CP4 masih memerlukan pengujian
bersama Aldi.

## 10. Status dan Blocker

| Komponen | Status |
| --- | --- |
| Kontrak API | Draf diperbarui; review tim pending |
| Implementasi security | Lulus pengujian terarah |
| Integrasi API | Lulus fixture dan PostgreSQL end-to-end |
| Docker smoke deployment | PASS |
| Pin dependency | Versi runtime sesuai |
| Kompatibilitas release privat | Belum diuji |
| Validasi overlay aktual | Perlu konfirmasi bukti |
| Kegagalan baru pada suite yang dibandingkan | 0 tersisa |
| Kegagalan legacy | 14; perlu tindak lanjut |
| Private model parity | Belum diuji |
| Aktivasi warehouse utama | Belum dilakukan |
| Integrasi frontend CP4 | Pending |
| Deployment production CP4 | Pending |
| Gate keamanan riwayat Git | BLOCKED sampai diverifikasi |
| Persetujuan publikasi | Pending |

## 11. Checklist Sebelum Pull Request

- [ ] Review kontrak bersama A1, A2 dan A4.
- [ ] Review daftar file dan isi commit.
- [ ] Pastikan tidak ada data penelitian atau credential dalam diff.
- [ ] Konfirmasi keamanan riwayat repository oleh pemilik.
- [ ] Konfirmasi branch cp4-integration.
- [ ] Review 14 kegagalan legacy bersama pemilik modul.
- [ ] Validasi release model privat.
- [ ] Jalankan pengujian ulang setelah integrasi branch.
- [ ] Uji frontend dan backend bersama A4.
- [ ] Dapatkan persetujuan reviewer.

Push dan Pull Request tidak dilakukan sebelum gate publikasi
dikonfirmasi.

Target Pull Request adalah cp4-integration, bukan main.

## 12. Kesimpulan

Backend CP4 telah diimplementasikan dan diuji secara lokal.
Security, integrasi API, lingkungan Docker dan pengujian
end-to-end PostgreSQL telah memperoleh hasil pengujian.

Empat kegagalan baru terkait kontrak keamanan telah diselesaikan.
Empat belas kegagalan yang tersisa telah terkonfirmasi pada baseline.

Pekerjaan siap untuk review lokal dan serah terima teknis.
Validasi model aktual, integrasi final dan publikasi masih
memerlukan persetujuan serta pengujian lanjutan.

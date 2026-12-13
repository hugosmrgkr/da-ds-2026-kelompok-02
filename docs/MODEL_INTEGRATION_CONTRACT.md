# Kontrak integrasi data, model, dan API — CP4

- Proyek: **Toba Health Insight**
- Penanggung jawab integrasi API: **Anggota 3 (Kasih)**
- Issue: **#28 — A3.1: API Contract and Routing**
- Branch kerja: `cp4/anggota-3`
- Baseline: `3259ad2` (setelah PR #26 dan #27)
- Versi draf: **1.0-rc4**

**Status: IMPLEMENTED AND LOCALLY TESTED — PENDING TEAM REVIEW.**

Implementasi backend CP4 telah tersedia dan diuji menggunakan fixture
rekaan serta PostgreSQL terisolasi. Persetujuan final kontrak bersama
A1, A2 dan A4 masih diperlukan.

Bukti pengujian, konfigurasi deployment, keterbatasan dan serah terima
frontend tersedia pada [CP4_DEPLOYMENT.md](CP4_DEPLOYMENT.md).

Validasi release model aktual, aktivasi warehouse utama, integrasi
frontend dan deployment publik belum dinyatakan selesai.

## CP4.1 Tujuan dan kepemilikan

- A1 (Ruben) menyediakan snapshot warehouse yang tervalidasi dan analitik `cp4-eda-v1`.
- A2 (Naheson) menyediakan kelayakan, prediksi, registry release dan evaluasi `cp4-h7-v1`.
- A3 (Kasih) menyediakan routing, serialisasi, otorisasi, pemetaan error, readiness,
  konfigurasi serving dan kontrak HTTP. A3 tidak menghitung ulang EDA atau fitur ML.
- A4 (Aldi) menggunakan kontrak HTTP untuk UI, visualisasi, dan storytelling.

Rujukan: [CP4_DATA_ANALYTICS.md](CP4_DATA_ANALYTICS.md),
[CP4_MODEL_SERVING.md](CP4_MODEL_SERVING.md), serta panduan tugas A3 dan
kontrak bersama CP4. Versi final kontrak harus direview bersama A1, A2, A4.

## CP4.2 Data dan definisi prediksi

| Aspek | Demo lama (synthetic) | Penelitian CP4 (actual) |
| --- | --- | --- |
| Target | `future_7d_mean_sbp` | Empat target pada satu tanggal D+7 |
| Histori | 7 hari kalender | D-2, D-1, D (3 hari kalender berturut-turut) |
| Keluaran | Satu estimasi rerata SBP | SBP/DBP pagi dan malam, mmHg |
| Sumber data | Warehouse demo dan artefak P2 lama | Snapshot notebook dan release H+7 yang cocok |

Urutan empat target CP4: `morning_sbp_avg`, `morning_dbp_avg`,
`evening_sbp_avg`, `evening_dbp_avg`. Pipeline A2 menerima 25 kolom
berurutan; pemilihan fitur internal mengikuti model release. Tanggal D adalah
`origin_date` (YYYY-MM-DD); bila tidak dikirim, A2 memakai tanggal pengamatan
terakhir pada snapshot, bukan tanggal komputer. Cutoff D+1 pukul 00.00
Asia/Jakarta (WIB). Tanggal target = D+7, bukan rerata tujuh hari dan bukan
rangkaian tujuh titik prediksi. Histori, waktu pengiriman, ketersediaan profil,
ID yang dikenal model, dan kecocokan cutoff release diperiksa oleh A2.

Grain harian = satu responden-tanggal; sesi = satu responden-tanggal-sesi
Pagi/Malam; profil = satu responden. Dua pembacaan SBP/DBP per sesi mengikuti
kontrak A1. Tekanan darah mmHg; durasi tidur/aktivitas menit; volume minuman
berkafein mL (bukan kadar kafein mg); merokok kali/hari (bukan batang).
Stress dan sitting tidak tersedia pada batch final. Missing bukan nol.
Kategori BP adalah referensi penelitian, bukan diagnosis atau rekomendasi klinis.

## CP4.3 Sumber, provenance, dan pemisahan jalur

| Fungsi internal | Pemilik dan penggunaan |
| --- | --- |
| `read_notebook_snapshot(db)` | A1; satu snapshot PostgreSQL tervalidasi, dengan profil, harian dan sesi |
| `notebook_eda(db, query, include_respondents=False)` | A1; payload EDA versioned, data individu opt-in untuk caller terotorisasi |
| `load_h7_release(run_dir, trusted_root=..., expected_manifest_sha256=...)` | A2; satu release dari direktori privat dan pin hash tepercaya |
| `eligibility_h7(snapshot, respondent_id, origin_date, release)` | A2; status kelayakan tanpa inferensi |
| `predict_h7(snapshot, respondent_id, origin_date, release)` | A2; inferensi satu origin, empat target |
| `evaluation_h7(snapshot, release)` | A2; tabel evaluasi dari satu release |

Snapshot membawa `run_id`, `data_version`, `profile_sha256`,
`quality_sha256`, dan `source_verified_independently`. SHA-256 memastikan
integritas versi, bukan bukti keaslian respons survei. Flag verifikasi sumber
tidak boleh diubah menjadi true hanya karena hash cocok. A2 mencocokkan
identitas batch dan hash terkait dengan release. Batch berbeda, provenance
hilang, release tidak tersedia, atau cutoff tidak didukung harus ditolak;
tidak ada fallback ke demo, model lain, angka contoh, atau training otomatis.

Path model dan pin manifest berasal dari konfigurasi operator yang disetujui,
bukan query/unggahan HTTP. Release dimuat sekali per konfigurasi terverifikasi;
kegagalan loader dicatat secara aman dan tidak menghalangi demo yang valid.
Data privat, artefak aktual, dan kredensial tidak masuk Git atau image publik.

## CP4.4 Rancangan endpoint dan dispatch sumber

Semua endpoint lama dipertahankan untuk jalur demo dengan makna dan bentuk
respons legacy yang sama. HTTP CP4 aktual adalah usulan berikut.

| Endpoint | Synthetic/empty | Actual terotorisasi |
| --- | --- | --- |
| GET `/api/meta` | Metadata legacy | Metadata aman, versi batch, filter berizin, capabilities |
| GET `/api/analytics` | Analitik legacy | Objek `notebook_eda` dari A1 (`cp4-eda-v1`) |
| GET `/api/quality` | Laporan kualitas legacy | Ringkasan flag dan denominator A1; tidak mengirim detail mentah |
| GET `/api/data-readiness` | Readiness legacy | Status snapshot dan kelayakan H+7 dari A2; agregat |
| GET `/api/model/predict-h7` | 409, sumber tidak sesuai | Prediksi empat target untuk satu ID/origin |
| GET `/api/model/evaluation-h7` | 200, `available=false` | Evaluasi agregat release yang cocok |
| GET `/api/model/predict`, `/api/model/predict-baseline` | Prediksi demo lama | Tidak tersedia (409); tidak digunakan untuk H+7 |
| GET `/api/model/comparison`, `/api/model/baseline` | Evaluasi demo lama | `available=false`; tidak menyajikan metrik sintetis sebagai aktual |
| GET `/api/data/export/{kind}` | Ekspor legacy sesuai guard existing | Admin berizin, proyeksi minimal `sessions`, `daily`, `participants`, CSV injection guard |
| GET `/health`, `/api/health` | Health teknis | Health teknis tanpa identitas, data penelitian, token, path atau konfigurasi privat |

Sumber kosong tidak menghasilkan prediksi. Sumber `unknown`/non-sintetis
yang belum diizinkan harus gagal tertutup. Periksa jenis sumber dan izin
sebelum membaca frame privat atau memproses ID. Bila snapshot aktual tidak
tersedia, analytics/quality mengembalikan status tidak tersedia, bukan
hasil legacy dari batch lain; readiness/evaluation memberi status eksplisit.

### Metadata, capabilities, dan filter (usulan)

Metadata aktual hanya diproyeksikan untuk caller berizin: `source_kind`,
`access_restricted`, `data_version`, `notebook_run_id` (= `run_id` snapshot),
status verifikasi sumber, counts, tanggal dan pilihan filter yang diizinkan.
Hash profil/kualitas digunakan internal untuk validasi; tidak perlu dikirim
sebagai daftar hash atau metadata mentah.

Usulan `capabilities`: objek dengan boolean `analytics`, `respondent_detail`,
`prediction_h7`, `evaluation_h7`, `export`, dan `reason_codes` per capability
yang tidak tersedia. Availability H+7 di tingkat aplikasi tidak berarti
semua responden layak; per-ID/origin tetap diperiksa saat request. Nama field
final perlu disepakati A4. UI tidak boleh menganggap flag sebagai otorisasi.

Filter analitik mengikuti A1: `start_date`, `end_date`, `province`, `city`,
`gender`, `occupation`, `education`, `age_group`, `session`, `respondent_id`.
Validasi rentang tanggal, kelompok usia dan sesi; filter individu hanya
untuk admin berizin. Filter sesi berlaku untuk distribusi sesi/konteks,
bukan menghilangkan satu sesi dari perhitungan harian/selisih berpasangan.
Filter analitik tidak melatih model, memilih release, atau menghitung ulang
metrik test. Prediksi memakai ID/origin eksplisit dan evaluasi memakai run.

### Analitik dan readiness aktual (usulan)

`notebook_eda` mempertahankan `available`, `contract_version`, `reason_code`,
metadata yang diproyeksikan, `scope`, `summary`, `daily_trend`,
`session_comparison`, `respondent_variability`, `respondent_summary`,
`distributions`, `lifestyle_associations`, `correlations`, `quality`,
dan `sensitivity`. `respondent_summary` default null; detail hanya untuk
admin dengan kebutuhan yang sah. Jika snapshot tidak tersedia, layanan internal A1 hanya mengembalikan
`available=false`, `contract_version`, `reason_code`, dan `metadata`.
Adapter HTTP memproyeksikan metadata yang diizinkan dan tidak mengarang
statistik atau menyisipkan hasil contoh. Nama bagian analitik di atas
berlaku ketika snapshot tersedia. Denominator, grain, unit dan cakupan
filter mengikuti A1. Nilai non-finite
atau missing diserialisasi menjadi JSON null, bukan NaN/Infinity.

`/api/quality` memakai ringkasan kualitas notebook (`grain=respondent_date`,
`n_catatan`, `flags`, `unavailable_variables`) dan denominator yang jelas.
Endpoint quality tanpa filter menggunakan cakupan batch penuh; quality
di dalam objek `notebook_eda` mengikuti filter analitik. Analisis utama mempertahankan
catatan bertanda; sensitivitas dilaporkan terpisah. Readiness aktual tidak
memakai `count_consecutive_windows` legacy sebagai indikator H+7. Usulan
field aktual: `contract_version`, `source_kind`, `available`, `source_run_id`,
`data_version`, `history_days=3`, `horizon_days=7`, `origin_date`,
`forecast_eligible_respondents`, `forecast_total_respondents`, `reason_codes`.
Hitung agregat kelayakan dengan A2 tanpa menjalankan prediksi. Bila release
belum tersedia, jumlah layak belum dapat ditentukan (null), bukan nol hasil
pengujian. Finalisasi bentuk readiness bersama A2/A4.

## CP4.5 Kontrak prediksi H+7 (usulan)

Request (ID dan tanggal fixture sintetis untuk pengujian saja):

```http
GET /api/model/predict-h7?respondent_id=DEMO-001&origin_date=2026-01-10
```

`respondent_id` wajib, tidak kosong, maksimum 40 karakter; `origin_date`
opsional dengan format tanggal kalender. Otorisasi tidak ditentukan oleh ID
request. Contoh respons sukses berikut adalah fixture buatan, bukan hasil riset.

```json
{
  "contract_version": "cp4-h7-v1",
  "source_kind": "actual",
  "available": true,
  "eligible": true,
  "respondent_id": "DEMO-001",
  "origin_date": "2026-01-10",
  "cutoff": "2026-01-11T00:00:00+07:00",
  "target_date": "2026-01-17",
  "history_days": 3,
  "horizon_days": 7,
  "unit": "mmHg",
  "prediction": {
    "morning_sbp_avg": 124.0,
    "morning_dbp_avg": 79.0,
    "evening_sbp_avg": 131.0,
    "evening_dbp_avg": 84.0
  },
  "category": {
    "Pagi": {"label": "Normal", "isolated_systolic": false, "low_value": false},
    "Malam": {"label": "Normal tinggi", "isolated_systolic": false, "low_value": false}
  },
  "model_name": "fixture-model",
  "model_run_id": "fixture-model-run",
  "source_run_id": "fixture-data-run",
  "data_version": "fixture-version",
  "reason_codes": [],
  "message": "Kategori referensi penelitian. Bukan diagnosis medis."
}
```

Contoh kategori di atas mengasumsikan profil dewasa. A2 menentukan kategori
dari nilai sebelum pembulatan. Tidak ada prediksi
bernilai nol sebagai pengganti error. Jika prediksi gagal, `prediction` dan
`category` null. `eligible=true` masih mungkin bila histori memenuhi syarat
tetapi inferensi gagal; `available` harus false. Riwayat, `last_observed` dan
`actual_at_target` bukan bagian dari output A2 saat ini; jika dibutuhkan A4,
perlu schema tambahan, proyeksi berizin dan review. Jangan mengarang titik
observasi/prediksi atau error untuk label yang belum ada.

## CP4.6 Kontrak evaluasi (usulan)

`GET /api/model/evaluation-h7` menggunakan `evaluation_h7(snapshot, release)`.
Respons mengikuti field A2: `contract_version`, `available`, `run_id`,
`source_run_id`, `forecast_cutoff`, `unit`, `validation_ranking`,
`validation_groups`, `test_summary`, `test_per_target`, `coverage` (split,
split_coverage, forecast_coverage), `category_summary`, `category_confusion`,
`limitations`, `reason_codes`, serta `best_ml_validation` dan
`best_overall_validation` bila tersedia. A3 memproyeksikan tabel agregat
berizin; tidak memaparkan ID, baris prediksi, atau input model mentah.
`source_kind` diusulkan sebagai metadata HTTP tambahan dari snapshot.
Jika unavailable, tabel kosong, identitas run/cutoff null dan alasan jelas.

Validation menentukan pemilihan model. Test adalah evaluasi retrospektif,
bukan forecast baru atau metrik yang dihitung ulang sesuai filter. Macro MAE
serta RMSE dalam mmHg dan macro R² adalah rerata metrik per target. R² bukan
akurasi persen. Cakupan split dan forecast harus ditampilkan. Performa dan
jumlah responden dibaca dari release terverifikasi, bukan di-hardcode.

## CP4.7 Pemetaan HTTP dan error (usulan)

| HTTP | Kondisi / kode |
| --- | --- |
| 200 | Sukses; readiness, quality, analytics atau evaluation yang tidak tersedia dapat mengirim `available=false` dengan alasan eksplisit |
| 401 | `AUTH_REQUIRED` (token tidak ada/tidak valid atau mode token wajib tetapi off) |
| 403 | `ACCESS_DENIED` (role tidak diizinkan atau izin data aktual belum aktif) |
| 404 | `UNKNOWN_RESPONDENT` setelah otorisasi dan validasi release/origin |
| 409 | `SOURCE_NOT_ACTUAL`, `PROVENANCE_UNAVAILABLE`, `INVALID_SNAPSHOT`, `MODEL_UNAVAILABLE`, `BATCH_MISMATCH`, `ORIGIN_BEFORE_MODEL_CUTOFF`, `ORIGIN_NOT_VERIFIED` pada jalur prediksi |
| 422 | `INVALID_INPUT`, `UNKNOWN_TO_MODEL`, `HISTORY_GAP`, `TIMESTAMP_CONFLICT`, `LATE_SUBMISSION`, `INVALID_HISTORY_BP` |
| 429 | `RATE_LIMITED` |
| 503 | `SERVICE_UNAVAILABLE`, `MODEL_PREDICTION_FAILED`, `INVALID_MODEL_OUTPUT` atau kegagalan warehouse/serving |

Error HTTP menggunakan `detail` yang aman dibaca pengguna dan `error_code`
stabil, serta `reason_codes` bila relevan. Validasi input FastAPI juga harus
ditangani A4 (detail dapat berupa daftar); jalur aktual perlu menghindari
pantulan input sensitif. Untuk kegagalan prediksi tidak ada angka keluaran
(`prediction=null`, `category=null` bila field dikirim). Jangan meneruskan
exception mentah, path, secret, stack trace, ID atau detail kesehatan pada
error. Error release yang rinci tidak dipaparkan ke pengguna. Pemetaan
non-2xx final dan contoh fixture harus diuji sebelum handoff.

## CP4.8 Kebijakan akses (usulan default konservatif)

- `ALLOW_ACTUAL_DATA_VIEW=true` **dan** `AUTH_MODE=token` **dan** token sah
  dengan peran yang diizinkan wajib pada jalur aktual, termasuk development.
- Default aktual: admin-only. Viewer agregat baru dapat dibuka bila tim
  menyetujui kebijakan dan proyeksi yang mencegah identifikasi, termasuk
  kelompok kecil dan filter yang dapat mengisolasi satu responden.
- Tanpa mapping token ke responden, token viewer tidak memberi izin membaca
  data individu; ID dalam query bukan bukti hak akses. Cegah kebocoran melalui
  meta/dropdown, quality, readiness, analitik, evaluasi, prediksi, ekspor,
  log, pesan error, trace, cache dan health. Guard dilakukan sebelum pembacaan
  snapshot dan inferensi. Request tanpa izin memperoleh 401/403 tanpa detail
  sumber, count, ID, atau versi privat. Pertahankan header no-store dan CORS.
- Demo sintetis tetap mengikuti mode autentikasi dan guard legacy; tidak
  mengaktifkan sumber aktual secara implisit. CSV aktual hanya memakai
  kolom yang diizinkan dan perlindungan formula injection.

## CP4.9 Rencana implementasi dan review

A3.1: review dokumen, schema, routing dan error bersama A1/A2/A4 (belum selesai).
A3.2: guard auth/role, tes auth off, 401/403 dan kebocoran metadata.
A3.3: routing, adapter HTTP, readiness, evaluasi/prediksi H+7 dan tes kontrak.
A3.4: dependency sesuai manifest release dan deployment terisolasi, mount
privat read-only. A3.5: regresi, laporan pengujian, dokumentasi dan handoff A4.

| Review / keputusan | Status |
| --- | --- |
| A1: nama field EDA, filter, provenance dan quality | PENDING |
| A2: request/response H+7, readiness, kode domain, release | PENDING |
| A4: schema HTTP, capabilities, error dan kompatibilitas UI | PENDING |
| Tim/pemilik data: otorisasi aktual dan aktivasi warehouse | PENDING |
| Ketua: branch tujuan PR dan gate keamanan riwayat Git | PENDING — publikasi diblokir sampai terverifikasi |

A3.1 pada commit pertama hanya perubahan dokumentasi. Pemeriksaan draf
membandingkan kontrak dengan source `notebook_read.py`,
`notebook_analytics.py`, `analytics_v2.py`, `prediction_h7.py`,
`bp_reference.py` dan dokumen handoff A1/A2 pada ZIP baseline. Belum
mengklaim perubahan endpoint, tes runtime, review tim atau aktivasi aktual. Gunakan fixture sintetis dan DB uji
terisolasi untuk tahap berikutnya; tidak mengubah warehouse utama, tidak
menjalankan ulang notebook penelitian, tidak mengirim data/model privat.
Commit lokal setelah review yang disyaratkan; push/PR hanya setelah gate
keamanan repo dan branch integrasi dikonfirmasi pemilik. Jangan melakukan
rewrite/force push sendiri.

---

# Referensi teknis legacy CP3/P2

Kontrak CP4 di atas adalah draf aktif untuk review. Jalur demo sintetis tetap
memakai perilaku existing, termasuk target `future_7d_mean_sbp`, histori tujuh
hari kalender, endpoint legacy, kontrak fitur, pemeriksaan integritas artefak,
status kompatibilitas batch, serta pembatasan akses dan provenance yang sudah
berlaku. Jangan mengganti target, metrik atau model demo dengan hasil aktual
atau menganggap rilis lama sebagai rilis H+7. Tidak ada perubahan runtime pada
A3.1.

Dokumen historis lengkap sebelum revisi CP4 tetap tersedia pada commit
`3259ad2`. Gunakan perintah read-only berikut bila diperlukan untuk memeriksa
kontrak atau bukti pengujian historis:

```powershell
git show 3259ad2:docs/MODEL_INTEGRATION_CONTRACT.md
```

Riwayat Git tidak diubah. Hasil pengujian lama bukan bukti pengujian CP4 pada
versi sekarang.
---

# Status Implementasi dan Verifikasi CP4

Pembaruan: 13 Desember 2026.

## Bukti Pengujian

| Pengujian | Hasil |
| --- | --- |
| Security | 52 passed |
| Integrasi API | 71 passed |
| Docker smoke test | PASS |
| Full backend suite | 491 passed, 14 failed, 21 skipped |
| Audit baseline | 14 kegagalan legacy terkonfirmasi |
| PostgreSQL targeted tests | 41 passed |
| PostgreSQL end-to-end | 1 passed |

Empat kegagalan baru yang berkaitan dengan perubahan kontrak keamanan
telah diselesaikan melalui penyesuaian assertion terhadap kebijakan
akses aktual CP4.

## Kebijakan Implementasi Aktual

- Data aktual membutuhkan token admin yang sah.
- AUTH_MODE=off tidak membuka data aktual.
- Jalur synthetic dan actual tidak saling menggantikan.
- Release model aktual yang tidak tersedia tidak menghasilkan
  prediksi atau evaluasi rekaan.
- Ekspor aktual dibatasi sesuai kebijakan otorisasi.

## Status Review

Kontrak ini belum merupakan persetujuan final seluruh anggota.

Schema, capabilities, error code dan integrasi frontend perlu
dikonfirmasi dalam review bersama A1, A2 dan A4.

Pengujian release privat dan deployment production masih pending.
Publikasi repository tetap mengikuti gate keamanan yang ditetapkan.

Runbook dan laporan lengkap:
[CP4_DEPLOYMENT.md](CP4_DEPLOYMENT.md).
# Verifikasi ETL, sumber data, dan kualitas CP4

Tanggal pemeriksaan: **13 Desember 2026 (WIB)**.

## Temuan yang menjelaskan perbedaan notebook dan website

Website membaca **snapshot database yang sedang aktif**, bukan langsung membaca file CSV atau menjalankan notebook ketika halaman dibuka. Karena itu, memperbaiki CSV atau menyelesaikan notebook preprocessing tidak otomatis mengganti data website. Identitas run, hash file, dan provenance harus cocok setelah batch dimuat ke database.

ZIP sumber semula berisi tiga notebook final, kode ETL, dan fixture sintetis, tanpa input privat atau model H+7 aktual. **Pengguna kemudian memberikan `catatan_harian.csv`, `hasil_preprocessing_final.csv`, dan `form_awal.csv`.** Seluruh 75 cell kode notebook preprocessing asli berhasil dijalankan pada salinan privat input tersebut. Notebook menghasilkan sendiri laporan kualitas dan status `READY`; status atau hash tidak direkayasa.

Hasil final yang direproduksi memiliki **798 × 30 nilai yang persis sama** dengan CSV final pengguna. Perbedaan byte hanya akhir baris: unggahan memakai CRLF, hasil eksekusi memakai LF; keduanya UTF-8 BOM. File input asli dan notebook tidak diubah. Paket runtime privat menggunakan satu set file hasil reproduksi beserta hash yang diterbitkan notebook tersebut agar validasi konsisten.

Batch aktual yang diverifikasi memuat **19 profil, 798 catatan harian, 42 tanggal, dan 1.596 sesi BP lengkap**, pada periode 28 Oktober–8 Desember 2026. Terdapat 143 catatan review, 60 konflik timestamp, 10 konflik merokok, 67 inkonsistensi, dan 81 pencilan; flag dapat bertumpuk. Semua 798 catatan tetap dipertahankan. Status keaslian sumber tetap **belum diverifikasi independen**. Database pengguna yang sebelumnya berjalan tidak dibuka; pemuatan dan pembacaan ulang dibuktikan pada PostgreSQL terisolasi.

Fixture sintetis tetap terpisah: 19 profil, 570 catatan harian, dan 1.140 sesi. Angka demo tersebut bukan angka batch aktual di atas.

Selain perbedaan snapshot, label kualitas perlu dibedakan:

| Kondisi | Arti yang benar | Perlakuan aplikasi |
| --- | --- | --- |
| Catatan diterima ETL | Kunci ID/tanggal diterima ke warehouse | Tetap masuk denominator catatan harian |
| `flag_outlier` | Pencilan menurut pemeriksaan notebook | Tetap dipertahankan dalam EDA utama; tersedia analisis sensitivitas |
| `flag_needs_review` | Satu atau beberapa aspek catatan perlu ditinjau | Bukan jumlah seluruh baris yang harus dibuang |
| Konflik merokok | Jawaban status dan jumlah merokok tidak konsisten | Variabel merokok pada view EDA menjadi null; data sumber tetap ada |
| Konflik waktu | Waktu pengamatan/pengiriman tidak memenuhi aturan notebook | Digunakan sebagai alasan penolakan histori H+7 |
| BP tidak lengkap | Dua pembacaan yang diperlukan untuk rerata notebook tidak lengkap | Nilai rerata tersebut null; tidak diganti dengan nol atau rerata satu pembacaan |
| `stress` dan `sitting` tidak ada | Variabel tidak dikumpulkan oleh formulir final | Dilaporkan sebagai variabel tidak tersedia, bukan kegagalan preprocessing |

Flag dapat bertumpuk pada satu catatan. Jumlah semua flag tidak boleh dianggap sebagai jumlah responden atau jumlah catatan unik bermasalah. Kelayakan prediksi juga tidak sama dengan kelengkapan umum: histori tiga hari, waktu pengiriman, identitas model, dan cutoff diperiksa secara terpisah.

## Perubahan yang dibuat

1. **Ringkasan kualitas aktual** sekarang memisahkan catatan dipertahankan, catatan review, jumlah sesi lengkap, jumlah hari dengan empat target tersedia, missing per variabel, dan definisinya. Angka dihitung dari snapshot aktual yang sama dengan analitik.
2. **Profil minimal berizin** pada ringkasan partisipan memuat kode tampilan EDA, umur, jenis kelamin, wilayah, pekerjaan, pendidikan, dan rentang tanggal pengamatan. Nama, ID sumber, jawaban kondisi kesehatan lengkap, serta waktu submit profil tidak ditambahkan ke response ini.
3. **Dry-run ETL aktual** menampilkan bahwa file baru divalidasi dan snapshot website belum berubah. Opsi `--report-dir` dapat menyimpan laporan agregat tanpa data per orang.
4. **Rekonsiliasi** sekarang memberi `database_matches_batch`, status provenance, dan tindakan berikutnya. Pemeriksaan membandingkan isi warehouse serta metadata notebook; kesamaan tabel lama saja tidak cukup apabila unit atau flag pada provenance berbeda.
5. **KPI sintetis** memakai label “Catatan harian diterima”. Filter sesi tidak lagi menghapus catatan harian ketika baris sesi pagi/malam belum ada. Jumlah sesi dan rata-rata BP tetap mengikuti sesi yang dipilih.
6. **Statistik variasi** mengembalikan null ketika belum ada cukup pengukuran untuk simpangan baku dalam responden, disertai jumlah responden yang memiliki statistik tersebut. Ini menghilangkan peringatan median pada kumpulan yang seluruhnya kosong.
7. **Sensitivitas periode sumber** untuk tanggal sebelum 3 Desember 2026 mengikuti kebijakan pada notebook EDA asli. Untuk batch yang berhasil direproduksi, kebijakan diikat ke kombinasi hash data, profil, dan kualitas, sehingga run baru dengan isi identik tetap menampilkan sensitivitas yang sama. Dataset lain tidak otomatis mewarisi batas periode tersebut; pemetaan run historis juga dipertahankan.

Manifest batch, file sumber, dan tiga notebook final tidak diubah. Penambahan ringkasan kualitas berada di response/laporan, sehingga hash identitas batch yang sudah ada tidak berubah.

## Sumber dan semantik model tetap terpisah

| Jalur | Analitik | Kesiapan model |
| --- | --- | --- |
| Sintetis | Kontrak legacy `/api/analytics`, gate teknis pasangan pembacaan, durasi tidur dalam jam | Histori 7 hari dan target rerata SBP masa depan 7 hari sesuai model demo lama |
| Aktual | Kontrak `cp4-eda-v1`, rerata dua pembacaan per sesi, unit asli notebook, flag/provenance notebook | Histori D−2 sampai D, empat target sesi pada **D+7** |

Routing di backend memilih adapter berdasarkan `source_kind`, setelah pemeriksaan akses. Endpoint demo tidak dijadikan fallback ketika model aktual tidak tersedia. Tiga kelompok merokok dan analisis sensitivitas aktual berasal dari adapter notebook, sedangkan kategori demo mempertahankan kontrak fixture historis. Satuan jumlah merokok mengikuti pertanyaan formulir dan notebook, yaitu **kali/hari**; volume minuman berkafein **mL**, bukan mg kafein.

## Cara memeriksa dan memuat hasil notebook

Gunakan petunjuk instalasi utama untuk menjalankan PostgreSQL dan mengatur `DATABASE_URL`. Untuk Docker, jalankan perintah Python di bawah melalui service `maintenance` pada project Compose yang tepat. Gunakan database aktual terpisah dari demo.

Pada skrip startup terbaru, `scripts/start_main.ps1 -Demo` memakai project **`tension-dashboard`**, port **8080**. Mode `-H7` memakai project **`tension-h7`**, port **8090**, dengan volume database terpisah. Gunakan nama project yang sama untuk seluruh perintah ETL, backup, dan pemeriksaan pada sumber tersebut. Opsi `-ProjectName` dan `-Port` dapat mengganti default. Jalankan kembali melalui skrip untuk mempertahankan pemilihan port; perintah Compose langsung harus menetapkan `WEB_PORT` yang sesuai sebelum menyalakan frontend.

Contoh validasi file melalui container untuk project aktual, setelah konfigurasi `.env` H+7 lengkap:

```bash
docker compose -p tension-h7 -f compose.yaml -f compose.cp4-h7.yaml --profile tools run --build --rm maintenance python -m etl.import_data --source-kind actual --dry-run
```

Perintah tersebut hanya memvalidasi file. Ganti opsi terakhir menjadi `--reconcile` untuk membandingkan dengan database project aktual, atau `--write-notebook` hanya ketika database aktual masih kosong.

Letakkan empat file dari **run preprocessing yang sama** pada folder privat yang dipilih:

| File | Peran |
| --- | --- |
| `hasil_preprocessing_final.csv` | Dataset harian final 30 kolom |
| `form_awal.csv` | Profil sumber yang hash-nya dicatat notebook |
| `laporan_kualitas_per_baris.csv` | Flag kualitas dengan kunci `source_row` |
| `status_data_preparation.json` | Status `READY`, identitas run, jumlah baris, dan hash ketiga CSV |

Validasi dengan Python lokal dan simpan laporan agregat. Jika menjalankan service Docker dengan mount proyek read-only, hilangkan `--report-dir` untuk mencetak hasil saja, atau pilih folder output terpisah yang dapat ditulis:

```bash
python -m etl.import_data --source-kind actual --notebook-dir data/private/notebook_work --dry-run --report-dir data/private/import_report
```

Periksa apakah database aktif sudah sama, tanpa perubahan data:

```bash
python -m etl.import_data --source-kind actual --notebook-dir data/private/notebook_work --reconcile
```

| `next_action` | Langkah berikutnya |
| --- | --- |
| `none` | Data dan provenance cocok. Periksa sumber serta versi pada website. |
| `write_empty_warehouse` | Gunakan `--write-notebook` untuk database PostgreSQL kosong. |
| `use_separate_actual_database` | Database yang dipilih berisi sumber lain. Pilih database/project aktual yang terpisah. |
| `stage_backup_activate` | Bangun staging, buat backup yang sudah diuji restore, lalu aktifkan snapshot baru. |

Untuk database aktual yang kosong:

```bash
python -m etl.import_data --source-kind actual --notebook-dir data/private/notebook_work --write-notebook
```

Untuk mengganti batch aktual yang sudah terisi, mulai dengan:

```bash
python -m etl.import_data --source-kind actual --notebook-dir data/private/notebook_work --stage-notebook
```

Gunakan `python -m scripts.backup_notebook_warehouse --help` untuk membuat backup dan bukti restore, lalu gunakan `--activate-notebook --verified-backup <path-verified-json>`. Aktivasi menolak backup usang, staging yang berubah, atau sumber sintetis. Jangan mengedit hash agar lolos validasi: perbaiki sumber atau pilih output run yang benar.

Sesudah aktivasi, jalankan rekonsiliasi lagi dan muat ulang website. Input privat, backup, dan model aktual tetap berada di folder privat; file tersebut bukan bagian source code untuk GitHub.

## Bukti pengujian

Suite regresi menggunakan fixture buatan. Reproduksi preprocessing dan verifikasi batch aktual menggunakan data yang baru diberikan pengguna, dijalankan lokal pada area privat dan PostgreSQL disposable; laporan ini hanya memuat ringkasan agregat.

| Pengujian yang dijalankan | Hasil |
| --- | --- |
| Loader notebook, snapshot reader, rekonsiliasi baru, analitik notebook, dan HTTP H+7 PostgreSQL | **33 passed**, PostgreSQL 16.2 disposable, tanpa skip |
| Analitik notebook, termasuk identitas konten untuk sensitivitas, dengan `RuntimeWarning` diperlakukan sebagai error | **9 passed** |
| Regresi analitik, laporan ETL, risiko, KPI, readiness, API aktual/sintetis, dan CP3 pada runtime demo terpasang | **74 passed, 1 skipped**; satu tes PostgreSQL tidak dijalankan pada invocation tanpa URL DB dan sudah lulus pada pengujian PostgreSQL di atas |
| Dry-run ETL fixture sintetis | 19 profil / 570 hari / 1.140 sesi; 0 karantina; tidak menulis database |
| Eksekusi preprocessing asli terhadap data pengguna | **75 cell kode selesai**; 798 × 30 nilai identik dengan CSV final yang diberikan; hanya akhir baris berbeda |
| Load, pembacaan snapshot, rekonsiliasi, dan replay batch aktual pada PostgreSQL 16.2 | **PASS**; 19 profil / 798 hari / 1.596 sesi; `database_matches_batch=true`, provenance terverifikasi, replay `ALREADY_LOADED` dengan fingerprint sama |
| Eksekusi EDA final asli terhadap batch aktual yang sama | **80 cell kode selesai**; 38 ekspor CSV dan 29 gambar tersimpan privat; notebook sumber dan empat input tetap identik |
| Kesetaraan EDA notebook dengan analitik backend setelah pembacaan PostgreSQL | **1.306 pemeriksaan agregat PASS**, tanpa perbedaan; toleransi absolut `1e-6` mengikuti pembulatan enam desimal pada ekspor CSV notebook |

Pengujian PostgreSQL mencakup load awal, replay idempoten, hash/provenance yang tidak cocok, rollback jika gagal, staging, aktivasi, pemulihan snapshot lama, serta API dari snapshot dan release uji. Pengujian ini membuktikan jalur teknis; angka evaluasi dan kelayakan responden aktual tetap harus dibaca dari data serta model privat yang benar.

Pemeriksaan kesetaraan EDA mencakup jumlah catatan/responden/tanggal, rerata BP dan perilaku, flag kualitas, tren 42 tanggal, perbandingan pagi–malam, korelasi, empat skenario sensitivitas, kelompok merokok/obat/hari kerja, serta konteks pengukuran. Periode review sumber tetap 3 Desember 2026 sesuai notebook. Ekspor yang memuat data per orang dan log eksekusi disimpan pada paket privat, terpisah dari source code GitHub.

Suite regresi terkait dapat diulang dari root proyek dengan environment test yang terpasang:

```bash
python -m pytest backend/tests/test_notebook_analytics.py backend/tests/test_notebook_import_workflow.py backend/tests/test_risk_analysis.py backend/tests/test_nahesson_cp4_risk_contract.py backend/tests/test_p2_kpi.py backend/tests/test_aldi_data_readiness.py backend/tests/test_cp4_actual_api.py backend/tests/test_cp3_stage1.py backend/tests/test_api_v2.py -q
```

Untuk suite PostgreSQL, tetapkan `NOTEBOOK_ETL_TEST_DATABASE_URL` dan `CP2_TEST_DATABASE_URL` ke PostgreSQL disposable localhost bernama `toba_cp2_test`, lalu jalankan:

```bash
python -m pytest backend/tests/test_notebook_etl.py backend/tests/test_notebook_read.py backend/tests/test_notebook_import_workflow.py backend/tests/test_notebook_analytics.py backend/tests/test_cp4_pg_e2e.py -q
```

### Identitas notebook yang dipertahankan

| Notebook final | SHA-256 |
| --- | --- |
| Preprocessing | `46cd45b6bb19b765ea439529fce3547b03965ed8f9326802d593280724965e7c` |
| EDA | `26bc8e9b2d9100c8fb564fd1c5e64247c2398c3e3771fe495f8e2be1bce3ccfb` |
| Modeling | `d38d50119b23230e13e141fbbcc1cff1aa7bb077ca5465367b190a3b066d5908` |

Ketiganya sama dengan file asli dalam ZIP sumber.

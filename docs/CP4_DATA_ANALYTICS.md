# Kontrak data dan analitik CP4

## Pembacaan internal

`backend/app/notebook_read.py` menyediakan `read_notebook_snapshot(db)`.
Fungsi ini mengembalikan `NotebookSnapshot`: `available`, `source_kind`,
`reason_code`, `metadata`, `profiles`, `daily`, dan `sessions`.
Metadata yang tersedia mencakup `run_id`, `data_version` (SHA-256 CSV
hasil preprocessing), hash profil dan kualitas, serta status verifikasi
independen sumber. Semua frame harus berasal dari satu snapshot PostgreSQL.

| Frame | Kunci | Isi |
| --- | --- | --- |
| `profiles` | `participant_id` dan `respondent_id` unik | Umur dalam tahun, demografi untuk filter, `profile_submitted_at` WIB, serta satu jawaban profil `bp_medication_profile` untuk analitik obat internal. |
| `daily` | `respondent_id`, `date` | 30 kolom final dalam urutan CSV, lima flag boolean, dan `quality_status`. `source_row` mengikuti provenance batch. |
| `sessions` | `participant_id`, `date_id`, `session` | Dua pembacaan SBP/DBP, jam, konteks, tanggal, dan kunci profil. Sesi diberi label `Pagi` atau `Malam`. |

Tanggal observasi menggunakan tanggal kalender. Timestamp harian dan
profil diinterpretasikan sebagai `Asia/Jakarta`. BP disimpan dalam mmHg,
aktivitas dan tidur dalam menit, serta minuman berkafein dalam mL. Frekuensi
merokok mengikuti label notebook dalam kali per hari. Stress dan sitting
tidak tersedia dalam batch final.

Adapter memeriksa state aktif, manifest, hash metadata, `run_id` setiap
provenance, kelengkapan relasi, dan jumlah baris. Snapshot dapat gagal
dengan `SOURCE_NOT_ACTUAL`, `PROVENANCE_UNAVAILABLE`, `BATCH_MISMATCH`, atau
`INVALID_SNAPSHOT`; hasil gagal berisi frame kosong. Fungsi ini tidak
mengakses file penelitian atau membuat tabel. Kontrak ini ditujukan bagi
Anggota 2 dan 3. Snapshot internal berisi ID dan data kesehatan sehingga
perlu diproyeksikan dan diotorisasi sebelum ada respons HTTP.

## Hasil analitik

`backend/app/notebook_analytics.py` menyediakan
`analytics_notebook(snapshot, query)`. `backend/app/analytics_v2.py`
menyediakan titik masuk internal `notebook_eda(db, query)` untuk integrasi
Anggota 3. Hasil `cp4-eda-v1` memiliki bagian berikut:

| Bagian | Definisi |
| --- | --- |
| `summary`, `daily_trend`, `distributions` | Rerata sesi memerlukan dua pembacaan untuk setiap ukuran. Rerata harian memerlukan kedua sesi. Tren tujuh hari hanya tersedia pada tujuh tanggal kalender berturut-turut dengan nilai yang tersedia. Distribusi memakai jumlah nilai valid, missing, simpangan baku sampel dan kuartil. |
| `session_comparison`, `respondent_variability` | Selisih malam dikurangi pagi dari catatan berpasangan. Bobot per catatan dan bobot setara per responden dilaporkan terpisah. Variabilitas membedakan simpangan baku antar rerata responden dan variasi di dalam responden. |
| `lifestyle_associations` | Usia per responden, durasi tidur, total aktivitas, pola makan, merokok, obat, volume minuman berkafein, konteks sesi, hari kerja, dan akhir pekan. Ringkasan kategori menyertakan denominator valid. Perbandingan dalam responden hanya memakai responden yang memiliki kedua kondisi. |
| `correlations` | Pearson dan Spearman gabungan, Pearson antarresponden dari rerata per orang, dan Pearson dalam responden setelah pemusatan per orang. Korelasi memerlukan minimal tiga pasangan dengan variasi pada kedua variabel. |
| `quality`, `sensitivity` | Jumlah flag dihitung pada cakupan filter. Analisis utama mempertahankan baris yang ditandai. Skenario sensitivitas terpisah untuk outlier, flag review, atau periode sebelum tanggal review yang berlaku untuk batch itu. Skenario obat bersifat asumsi dan hanya tersedia jika diminta serta syarat notebook terpenuhi. |
| `respondent_summary` | Secara default `null`. Panggilan internal yang sudah diberi izin dapat meminta kode EDA, statistik, dan tren per responden. |

Riwayat merokok dihitung dari jawaban asli untuk seluruh batch sebelum
filter tanggal. Baris konflik tidak mendapat kategori atau frekuensi
merokok EDA. Analitik obat memakai profil asli jika cakupannya lengkap,
dengan riwayat harian sebagai metode tersendiri jika profil obat tidak
tersedia. Filter sesi berlaku pada distribusi BP per sesi dan konteks
pengukuran. Statistik harian dan perbandingan malam–pagi tetap memakai
dua sesi yang sesuai dari hari yang sama. Nilai yang hilang direpresentasikan
sebagai `null`.

## Pengujian dan handoff

`backend/tests/test_notebook_read.py` memakai fixture PostgreSQL terisolasi
yang sama dengan tes ETL. `backend/tests/test_notebook_analytics.py`
menggunakan data rekaan untuk memeriksa rerata, filter, kelompok, kualitas,
dan korelasi. Model dan API dapat menggunakan frame dan kontrak di atas.
Integrasi endpoint, otorisasi HTTP, dan penayangan dashboard dimiliki
Anggota 3 dan 4.

Hasil verifikasi implementasi ini:

- 46 tes terfokus lulus untuk adapter, analitik, ETL, risiko, KPI,
  dan API existing dengan PostgreSQL uji terisolasi.
- Pembanding independen dari empat berkas final memeriksa proyeksi
  798 catatan, 19 profil, 42 tanggal, 1.596 sesi, dan flag kualitas pada
  salinan PostgreSQL privat. Rerata BP, tren harian, moving average,
  kelompok merokok, volume minuman berkafein, kelompok obat, dan
  korelasi Pearson yang diperiksa cocok. Proses ini tidak menjalankan
  ulang notebook penelitian atau menulis ke database.
- Angka tersebut adalah hasil pemeriksaan untuk batch ini saja. Suite
  lengkap dan perubahan pada warehouse utama berada di luar pemeriksaan
  implementasi ini.

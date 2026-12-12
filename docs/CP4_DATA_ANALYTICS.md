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

## Bukti penyelesaian Anggota 1

Branch kerja `cp4/anggota-1` berasal dari `ffcabbf` di klon bersih.
Implementasi awal sudah tersedia di commit `6dc6d43`. Verifikasi terakhir
mencakup tes tambahan untuk profil tanpa provenance dan duplikasi tiga
kunci asli.

| Tahap | Hasil verifikasi |
| --- | --- |
| A1.1 | Dry-run aktual dan sintetis lulus. Warehouse utama diperiksa read-only. Sumber aktif masih terdiri dari 570 catatan, 19 profil, 30 tanggal, dan 1.140 sesi. Batch final belum diaktifkan. |
| A1.2 | Tes PostgreSQL terisolasi memeriksa satu profil per ID, satu catatan per ID–tanggal, dan satu sesi per ID–tanggal–sesi. Kunci ganda ditolak PostgreSQL. Adapter menolak profil/harian/sesi yang kehilangan relasi, hash yang berbeda, dan flag yang tidak valid. |
| A1.3 | Pembacaan ulang di salinan PostgreSQL privat cocok dengan empat berkas final untuk 798 catatan, 19 profil, 42 tanggal, 1.596 sesi, 30 kolom, dan enam kolom kualitas. Jumlah catatan perlu review adalah 143. Rerata SBP/DBP harian yang diperiksa cocok dengan pembanding independen. |
| A1.4 | Tes fixture mencakup riwayat merokok sebelum filter, konflik pelaporan, denominator, perbandingan obat, volume kafein, korelasi, dan pemisahan skenario sensitivitas. Pemeriksaan paralel sebelumnya juga mencocokkan tren dan moving average pada batch final. |
| A1.5 | 50 tes terfokus lulus dari klon bersih untuk adapter, analitik, ETL, risiko, KPI, dan API existing. Pemeriksaan menghasilkan satu peringatan deprekasi TestClient. Suite lengkap tidak dijalankan ulang. |

Pemeriksaan paritas membaca data final dan salinan PostgreSQL secara
lokal. Angka di atas merupakan verifikasi satu batch. Kode tidak
memakai jumlah tersebut sebagai batas. Empat belas kegagalan suite
legacy yang sebelumnya direproduksi mencakup parser lama, pesan gate
kualitas, dan kompatibilitas artefak model. Modul terkait tetap sama
dengan baseline pada pemeriksaan diff. Hasil tes terfokus CP4 tidak
menggantikan status suite penuh.

### Checklist serah terima

- [x] A2 menerima `read_notebook_snapshot(db)`, identitas batch, profil,
  tanggal, pembacaan BP, timestamp WIB, dan flag dari frame internal.
- [x] A3 menerima `notebook_eda(db, query)`, bentuk payload `cp4-eda-v1`,
  serta status gagal membaca snapshot. A3 menangani serialisasi
  timestamp, pemetaan error, otorisasi, dan pemasangan ke endpoint.
- [x] A4 menerima definisi statistik, satuan, denominator, cakupan
  filter, dan perbedaan hasil utama dengan sensitivitas.
- [ ] Ketua menetapkan branch integrasi dan menyetujui PR. Branch
  `cp4-integration` belum tersedia saat pengecekan remote terakhir.
- [ ] Pemilik repository menyelesaikan penanganan 11 referensi PR lama
  dan mengonfirmasi gate publikasi.
- [ ] Pemilik data menyetujui aktivasi warehouse utama bila diperlukan.
  Pengembangan A2–A4 dapat memakai PostgreSQL terisolasi.

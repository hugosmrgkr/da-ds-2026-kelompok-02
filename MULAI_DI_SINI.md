# Tension CP4 — mulai di sini


## Revisi 2 — upgrade dari instalasi H+7 sebelumnya (Windows)

**Data/model lokal dan warehouse yang sudah bekerja tidak perlu dipindahkan atau diimpor ulang.**
Tutup tab website; simpan salinan proyek lama bila diperlukan. Letakkan `Tension_CP4_Source_Revisi2.zip` pada `D:\Semester 5`, lalu jalankan:

```powershell
Expand-Archive -LiteralPath "D:\Semester 5\Tension_CP4_Source_Revisi2.zip" -DestinationPath "D:\Semester 5\Tension_CP4_Source_Siap_GitHub" -Force
Set-Location "D:\Semester 5\Tension_CP4_Source_Siap_GitHub\mental-health-dashboard"
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\start_main.ps1 -H7 -LocalAccess
```

Buka http://localhost:8080 dan tekan Ctrl+F5. `-LocalAccess` hanya untuk komputer pribadi/tepercaya:
port tetap terikat pada loopback, token admin dibaca dari file privat dan diteruskan oleh proxy lokal.
Backend tetap memeriksa token, hash model, dan hak akses. Semua pengguna/proses di komputer yang sama
berpotensi mengakses dashboard selama mode ini aktif; jangan gunakan untuk hosting atau komputer bersama.
Untuk kembali ke autentikasi token biasa: `.\scripts\start_main.ps1 -H7`.
Jika proxy lokal belum terverifikasi, script berhenti dengan petunjuk menggunakan mode token.

Tidak perlu `-LoadNotebook` untuk database H+7 yang sudah terisi batch lama yang sama.
Untuk instalasi baru, ekstrak bundle data/model lokal sebelumnya ke root proyek, jalankan
`py -3.12 scripts/configure_local_h7.py`, lalu tambahkan `-LoadNotebook` saat startup pertama.
Jangan hapus `.env`, `data/private`, atau volume PostgreSQL. Jangan commit file privat ke GitHub.

Lihat [catatan revisi 2](docs/CP4_REVISI_2.md) untuk penjelasan statistik, kelayakan, dan batas pengujian.

## Yang sudah disiapkan

Proyek berisi frontend delapan halaman, API, ETL hasil notebook, integrasi prediksi
H+7 empat target, tes, konfigurasi Docker, serta dokumentasi hasil perbaikan.
Notebook final asli tetap dipertahankan.

Data yang Anda kirim kemudian sudah diproses ulang dengan notebook asli,
diverifikasi, dimuat ke PostgreSQL uji, dan dipakai melatih model H+7. Hasil tersedia
dalam **dua ZIP**:

- `Tension_CP4_Source_Siap_GitHub.zip`: source, tes, notebook, dokumentasi, dan demo sintetis.
- `Tension_CP4_Data_Model_Lokal.zip`: batch aktual serta release model H+7 untuk pemakaian lokal. **Jangan push ZIP ini atau isinya ke GitHub.**

## Cara tercepat menjalankan data aktual yang sudah disiapkan

Letakkan kedua ZIP di satu folder. Jalankan PowerShell dari folder tersebut:

```powershell
Expand-Archive .\Tension_CP4_Source_Siap_GitHub.zip -DestinationPath .\Tension_CP4
Expand-Archive .\Tension_CP4_Data_Model_Lokal.zip -DestinationPath .\Tension_CP4\mental-health-dashboard
Set-Location .\Tension_CP4\mental-health-dashboard
py -3.12 scripts/configure_local_h7.py
.\scripts\start_main.ps1 -H7 -LoadNotebook
```

Nyalakan Docker Desktop terlebih dahulu. Konfigurator hanya memerlukan Python 3.12
standar, tanpa instalasi library Python di host. Semua dependency aplikasi diinstal
oleh Docker. Buka **http://localhost:8080**, lalu masuk menggunakan `ADMIN_TOKEN`
yang baru dibuat di **`data/private/access_tokens.txt`**. Token tersimpan lokal dan
tidak dicetak pada log konfigurator. Pengulangan konfigurator mempertahankan
password database serta token yang sudah valid.

Script memakai database aktual baru pada project `tension-h7`, terpisah dari demo.
`-LoadNotebook` memvalidasi lalu memuat ke warehouse kosong; pengulangan batch sama
bersifat idempotent. Batch lain yang sudah aktif tidak akan ditimpa secara paksa.
Untuk instalasi lama, baca bagian B.5 sebelum memilih project/volume.

**Hasil batch:** 19 profil, 798 catatan, 42 tanggal, 1.596 sesi. Pada origin
**8 Desember 2026**, 2 responden layak untuk prediksi **15 Desember 2026**;
17 lainnya memiliki konflik timestamp pada histori terakhir. Ini bukan prediksi
7 hari dari tanggal komputer dibuka. Untuk origin yang lebih baru, perlu data baru
yang memenuhi syarat dan run preprocessing/model baru yang cocok.

## A. Menjalankan demo dengan cepat (Windows)

1. Ekstrak ZIP. Buka folder `mental-health-dashboard` di VS Code.
2. Nyalakan Docker Desktop. Jalankan di terminal PowerShell dari folder proyek:

   ```powershell
   .\scripts\start_main.ps1 -Demo
   ```

3. Buka **http://localhost:8080**.

Script menyiapkan `.env` jika belum ada, membangun aplikasi, menunggu database/API,
dan memuat contoh sintetis **hanya jika warehouse kosong**. Bila sudah terisi,
data tidak diganti otomatis. Paket demo memakai sumber/model sintetis yang sesuai;
label demo tetap ditampilkan.

Untuk menjalankan kembali tanpa ETL:

```powershell
.\scripts\start_main.ps1
```

Demo menggunakan project Docker `tension-dashboard`. Jangan menghapus volume
database untuk memperbaiki masalah tampilan.

### Alternatif terminal Linux/macOS

```bash
# Salin hanya jika .env belum ada.
test -f .env || cp .env.example .env
docker compose up --build -d --wait db backend frontend
# Jalankan pemuatan ini pada warehouse demo yang masih kosong.
docker compose --profile tools run --build --rm maintenance python -m etl.import_data --synthetic --commit --summary
```

ETL menolak penggantian warehouse berisi data tanpa prasyarat yang sesuai. Jangan
menambahkan opsi pemaksaan untuk menimpa data aktual.

## B. Memasang hasil preprocessing dan model aktual tim

### 1. Untuk mengganti dengan keluaran notebook berikutnya

Masukkan empat berkas dari **satu run preprocessing yang sama** ke
`data/private/notebook_work/`:

- `hasil_preprocessing_final.csv`
- `form_awal.csv`
- `laporan_kualitas_per_baris.csv`
- `status_data_preparation.json`

Salin juga **folder run modeling lengkap**, misalnya
`data/private/notebook_work/hasil_modeling_h7/run_.../`. Folder tersebut harus
berisi `status_modeling.json`, seluruh CSV agregat yang dicatat dalam manifest,
dan folder `PRIVAT/` beserta model/fitur/prediksinya. Jangan hanya menyalin
`model_h7.joblib`. Jangan mengubah isi CSV, line ending, atau manifest: hash dipakai
untuk memastikan model dan data berasal dari snapshot yang sama.

Bundle lokal di atas sudah memiliki keluaran lengkap. Tidak perlu menjalankan ulang
notebook untuk memakai batch ini. Untuk data berikutnya, jalankan notebook lokal
mengikuti [notebooks/README.md](notebooks/README.md). Hash manifest harus mengikuti
file yang benar-benar dihasilkan; jangan disalin dari run sebelumnya.

### 2. Periksa input dan versi model

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-h7.txt
.\.venv\Scripts\python.exe -m etl.import_data --source-kind actual --dry-run
# Ganti run_... dengan nama folder run yang Anda miliki.
$run = 'data/private/notebook_work/hasil_modeling_h7/run_...'
.\.venv\Scripts\python.exe scripts/check_h7_release.py --run-dir $run
```

Dry-run memeriksa input saja, belum mengisi database. Pemeriksaan release menampilkan
SHA-256 manifest dan versi paket yang dibutuhkan tanpa membuka isi prediksi per orang.
Jika `package_compatible` bernilai false, sesuaikan runtime dengan
`required_versions` dari manifest yang dipercaya. Runtime H+7 bawaan mengikuti
NumPy 2.1.3, pandas 2.2.3, scikit-learn 1.6.1; runtime model demo terpisah.
Jangan mengubah nomor versi di manifest untuk memaksa lolos.

### 3. Isi konfigurasi lokal

```powershell
.\.venv\Scripts\python.exe scripts/make_secrets.py
```

Simpan token admin/viewer yang dihasilkan untuk login. Di `.env`, isi:

```dotenv
CP4_H7_PRIVATE_RUN_DIR=C:/lokasi/proyek/data/private/notebook_work/hasil_modeling_h7/run_...
CP4_H7_MANIFEST_HASH=SALIN_manifest_sha256_DARI_PEMERIKSAAN
CP4_H7_VIEWER_HASH=SALIN_VIEWER_TOKEN_SHA256
CP4_H7_ADMIN_HASH=SALIN_ADMIN_TOKEN_SHA256
CP4_H7_ALLOW_ACTUAL=true
```

Gunakan path lengkap dengan `/` pada Windows. Hash admin dan viewer harus berbeda.
Jangan menaruh token mentah pada variabel hash. Jika database lama sudah ada,
pertahankan `POSTGRES_PASSWORD` yang dipakai database tersebut; mengganti teks
password di `.env` tidak mengganti password volume PostgreSQL yang sudah dibuat.
Untuk database baru gunakan password URL-safe dari script (huruf, angka, `_`, `-`);
karakter seperti `@`, `/`, `:`, `?`, `#` memerlukan URL encoding jika dirangkai ke
`DATABASE_URL` secara manual.

### 4. Jalankan stack aktual, kemudian muat batch

```powershell
.\scripts\start_main.ps1 -H7
$dc = @('compose', '-p', 'tension-h7', '-f', 'compose.yaml', '-f', 'compose.cp4-h7.yaml')
docker @dc --profile tools run --build --rm maintenance python -m etl.import_data --source-kind actual --dry-run
docker @dc --profile tools run --rm maintenance python -m etl.import_data --source-kind actual --reconcile
# Untuk warehouse aktual baru yang masih kosong:
docker @dc --profile tools run --rm maintenance python -m etl.import_data --source-kind actual --write-notebook
```

Stack aktual baru memakai **project `tension-h7`, volume terpisah, port 8080**.
Buka **http://localhost:8080**, masukkan token admin, lalu periksa Kelola Data dan
Prediksi Tekanan Darah. Viewer tidak diberi akses individual aktual. Setelah ETL,
muat ulang website agar metadata sumber dibaca kembali.
Gunakan kembali `start_main.ps1 -H7` untuk menyalakan/restart stack aktual. Jika
menjalankan `docker compose ... up` sendiri, atur `WEB_PORT=8080` dan pastikan tidak terjadi konflik dengan
port demo 8080 dari `.env`.

`--write-notebook` mengisi warehouse kosong atau memverifikasi pemuatan ulang batch
yang sama. Jika rekonsiliasi menyebut database sudah berisi batch berbeda, jangan
menjalankan penggantian secara paksa. Gunakan prosedur pada bagian C.

### 5. Bila database aktual lama sudah ada

Gunakan project lama yang benar, bukan stack baru. Untuk instalasi lama bernama
`tension-dashboard`, contohnya:

```powershell
.\scripts\start_main.ps1 -H7 -ProjectName tension-dashboard -Port 8080
```

Perintah maintenance pada contoh sebelumnya juga harus memakai
`-p tension-dashboard`. Cara ini mempertahankan volume lama. Periksa sumber/batch
dahulu; warehouse sintetis tidak boleh diberi label ulang sebagai aktual.

## C. Jika website masih menampilkan batch lama

Penyebab yang perlu dibedakan:

| Kondisi | Tindakan |
| --- | --- |
| CSV selesai dipreprocess, tetapi belum pernah dimuat | Jalankan dry-run, rekonsiliasi, lalu pemuatan ke warehouse kosong. |
| Warehouse aktual lama tidak memiliki provenance notebook | Siapkan batch final melalui staging dan pergantian terverifikasi. |
| Batch/model/hash berbeda | Gunakan keluaran preprocessing dan model dari snapshot yang sama. |
| Ada `flag_needs_review`/outlier | Tinjau catatan; flag ini tidak otomatis berarti angka BP tidak valid. |
| Riwayat tidak layak H+7 | Periksa tiga tanggal berturut-turut, bacaan, profil, timestamp/cutoff dan penjelasan API. |

Untuk mengganti **warehouse aktual yang sudah terisi**, alurnya:

1. Buat backup dan uji restore menggunakan `scripts/backup_notebook_warehouse.py`.
2. Jalankan `--stage-notebook` untuk membangun snapshot baru terpisah.
3. Jalankan `--activate-notebook --verified-backup PATH_BUKTI.verified.json`.
4. Simpan `archive_schema` dan fingerprint aktif untuk rollback.

Perintah lengkap dan prasyarat ada di bagian **Pergantian dataset aktual** pada
[README.md](README.md) serta [docs/CP4_ETL_VERIFICATION.md](docs/CP4_ETL_VERIFICATION.md).
Backup, staging, aktivasi dan rollback tidak dijalankan terhadap komputer/database
Anda saat pengerjaan ZIP ini.

## D. Apa arti prediksi 7 hari ke depan?

Kontrak notebook final adalah **satu prediksi pada tanggal D+7**, dengan empat
nilai SBP/DBP pagi/malam, berdasarkan tiga hari D−2..D. Grafik tidak mengarang
nilai pada D+1..D+6. Perubahan dari D adalah perubahan yang diprediksi;
error baru ada jika pengukuran aktual valid pada D+7 sudah tersedia.

Kategori tekanan darah adalah referensi untuk usia dewasa yang valid, bukan diagnosis.
Model, tanggal cutoff, batch sumber, cakupan, dan alasan ketidaklayakan ditampilkan
agar hasil dapat diperiksa. Angka evaluasi tidak ditulis manual dari laporan lama.

## E. Menyiapkan perubahan ke GitHub

ZIP ini tidak berisi `.git`, token, database, folder privat atau dependency lokal.
Ekstrak di folder terpisah, salin perubahan ke working copy repository Anda,
dan jangan menimpa `.git`, `.env`, `data/private` atau volume Docker lama.

Daftar berkas yang berubah ada di `docs/CP4_CHANGE_MANIFEST.json`. Dari repository
Anda sendiri, periksa perubahan lalu gunakan branch tugas:

```powershell
git status
git switch -c cp4/anggota-4
git diff --check
# Tinjau perubahan sebelum staging; direktori privat/model aktual tetap diabaikan.
git add -- frontend backend etl scripts docs compose.yaml compose.cp4-h7.yaml compose.cp3-demo.yaml compose.prod.yaml .env.example .gitignore README.md MULAI_DI_SINI.md buat_zip.py models/demo_cp4
git diff --cached --stat
git diff --cached --check
git commit -m "Selesaikan integrasi CP4, ETL notebook, dan prediksi H+7"
```

Jika branch sudah ada, gunakan `git switch cp4/anggota-4` tanpa `-c`.
Perintah staging harus diperiksa terhadap working copy Anda, terutama jika ada
perubahan pribadi lain. Setelah pemilik repository menyelesaikan pemeriksaan
riwayat privat yang disebut dalam panduan tim, push branch tersebut:

```powershell
git push -u origin cp4/anggota-4
```

Tidak ada commit/push/PR yang dilakukan dari sesi ini. ZIP tanpa `.git` tidak dapat
membuktikan riwayat repository remote bersih.

## F. Pengujian ulang

```powershell
Set-Location frontend
npm ci
npm test
npm run build
Set-Location ..
```

Tes browser dan PostgreSQL beserta status yang benar-benar dijalankan dicatat di
[docs/CP4_HASIL_PERBAIKAN.md](docs/CP4_HASIL_PERBAIKAN.md) dan
[docs/CP4_UI_ACCEPTANCE.md](docs/CP4_UI_ACCEPTANCE.md). Data aktual, model, PostgreSQL, API dan browser telah diuji pada lingkungan
terisolasi. Build image Docker serta pemakaian volume di komputer Anda belum
dapat dijalankan dari lingkungan pengerjaan ini; ikuti langkah startup di atas.

# Tahap 3 dari 3 — Kafein dan pipeline preprocessing-only

Prasyarat: paket 01 dan 02 sudah masuk branch main. Tambahan modul `caffeine_v3.py`, CLI `etl/preprocess_daily_v3.py` dan tes. Tidak mengubah ETL/warehouse lama atau model aktif.

## Kontrak kafein

Empat kolom sumber -> satu kolom `caffeine_total_ml`:

    200 * jumlah porsi kopi + 200 * jumlah porsi teh/cokelat
    + 200 * jumlah saset energi + total ml kemasan/terukur

- Patokan 200 ml kopi dan teh/cokelat tercantum pada pertanyaan 24. Berdasarkan keputusan tim untuk menyamakan standar, energi seduhan menggunakan default 200 ml per saset. Pertanyaan energi menyebut saset tanpa angka ml, sehingga 200 ml dicatat sebagai estimasi standar tim, bukan volume terukur atau kutipan dari formulir. Parameter `--energy-serving-ml` tetap tersedia untuk konfigurasi lain yang disetujui dan dicatat dalam ringkasan.
- Contoh: kopi 2 porsi, teh 1 porsi, energi 1 saset, kemasan `Kopi 180, Teh 350` menghasilkan 1330 ml.
- Pertanyaan 25 opsional: field benar-benar kosong berarti tidak ada tambahan volume yang dilaporkan di luar pertanyaan 24, sesuai instruksi skip form. Nol internal hanya dipakai untuk komponen penjumlahan ini; bukan pengukuran nol atau imputasi missing umum. Jika salah satu komponen jumlah porsi wajib kosong/tidak pasti, total tetap kosong. Tanda `NaN` yang tertulis bukan skip kosong. Format kemasan memakai integer ml; semua jenis harus dikenali; input ambigu (mis. `>3 porsi`, format kemasan campur teks tak dikenali) ditandai, tidak ditebak atau dijumlah parsial.
- Output ini adalah estimasi volume minuman berkafein (ml), bukan kadar kafein (mg). Jangan menghitung minuman yang sama dua kali. Empat kolom mentah tetap utuh di incoming, tidak ikut output bersih; jejak nomor record dan hash sumber disediakan.

## Instalasi dan pengujian

Pastikan working tree bersih, jalankan `git pull --ff-only origin main`, lalu ekstrak ZIP ke root Tension-dashboard.

```powershell
python -m pytest backend/tests/test_daily_v3_schema.py backend/tests/test_daily_v3_lifestyle.py backend/tests/test_daily_v3_caffeine.py -q
python -m etl.preprocess_daily_v3
```

CLI default input `data/private/incoming/catatan_harian.csv`; output `data/private/processed/daily_v3/`. Tidak membuka PostgreSQL. Folder output baru wajib berada di bawah `data/private/processed/`; batch yang sudah ada tidak ditimpa.

Default volume energi sudah 200 ml per saset. Tidak perlu menambahkan `--energy-serving-ml 200`.

Untuk batch terbaru yang dikonfirmasi seluruhnya aktual oleh operator, ekspor ke folder baru:

```powershell
python -m etl.preprocess_daily_v3 --confirm-all-actual --output-dir data/private/processed/daily_v3_energy200
```

Gunakan folder output berbeda jika sudah ada.

## Hasil dan batasan

- 43/43 tes preprocessing v3 lulus. Uji pada CSV terbaru dengan standar default 200 ml dan `--confirm-all-actual`: 798 masuk, 798 keluar, 798 diklasifikasikan actual berdasarkan konfirmasi operator, 0 simulation, 0 unclassified; seluruh `caffeine_total_ml` terisi. Provenans 114 catatan yang sebelumnya berlabel simulasi masih memerlukan verifikasi terhadap respons asli Google Forms. Tanpa konfirmasi, mode historis tetap berlaku.
- 33 konflik merokok tetap dicatat, tidak dikoreksi otomatis.
- 599 isian kemasan kosong, diperlakukan menurut skip opsional form. Semua nilai mentah tetap ada.
- Pada pemeriksaan regresi sebelumnya: 132 lulus (termasuk 40 tes v3 saat itu), 5 gagal. Seluruh rangkaian regresi lama tidak dijalankan ulang dalam pembaruan ini. Kelima kegagalan berasal dari `test_fruit_binary.py` yang mengharapkan missing buah menjadi Tidak, dan sudah ada pada ZIP asal (diverifikasi ulang: 5 gagal, 22 lulus pada file itu). Tidak mengubah tes/aturan lama dalam paket ini. Bukan klaim semua tes repo lulus.
- Tidak memuat profil aktual, tidak melakukan pemeriksaan ID terhadap profil, tidak deduplikasi, tidak menentukan outlier/validitas klinis, tidak imputasi, tidak membangun sesi agregat, tidak ETL ke database, tidak EDA, tidak deployment. Hasil adalah kandidat data untuk tahap validasi berikutnya.
- Pipeline CP2 lama tetap mengharapkan 28 kolom; jangan jalankan `etl.import_data` pada CSV revisi atau keluaran v3 sampai kontrak ETL/warehouse ditindaklanjuti. Kode model lama mengharapkan sleep_hours dan variabel lama. Jangan mengganti fixture sample atau data warehouse aktif.

### File keluaran privat

- `catatan_harian_actual_preprocessed.csv` dan `catatan_harian_simulation_preprocessed.csv` (terpisah).
- `catatan_harian_unclassified_preprocessed.csv` (header-only pada batch ini; menahan record yang sumbernya belum diketahui jika ada).
- `preprocessing_issues.csv` (nomor record, sumber, kolom, kode; tanpa nilai mentah).
- `preprocessing_summary.json` (hash input, jumlah record, parameter konversi, ringkasan isu).

## Push

```powershell
git check-ignore -v data/private/incoming/catatan_harian.csv data/private/processed/daily_v3/catatan_harian_actual_preprocessed.csv
git status --short
git add backend/app/caffeine_v3.py etl/preprocess_daily_v3.py backend/tests/test_daily_v3_caffeine.py docs/PREPROCESS_V3_03_CAFFEINE.md
git diff --cached --stat
git commit -m "fix(preprocessing): standardize energy sachets to 200 ml"
git pull --rebase origin main
git push origin main
```

Periksa output `git status` dan hindari `git add .`, `git add -f`, `git push --force`. ZIP hanya berisi kode, tes dengan fixture buatan dan dokumentasi, tanpa data kesehatan responden. Tidak perlu restart Docker pada tahap preprocessing ini.

## Opsi koreksi provenans batch (konfirmasi operator)

Jika tim telah mengonfirmasi seluruh batch 28 Oktober–8 Desember 2026 sebagai aktual, gunakan `--confirm-all-actual`. Mode default historis tetap tersedia. Opsi ini menggabungkan catatan pada periode 3–8 Desember ke file aktual, tanpa mengubah nilai hasil preprocessing atau mengklasifikasikan tanggal di luar periode sebagai aktual. `preprocessing_summary.json` mencatat klasifikasi historis, jumlah yang diklasifikasi ulang, hash CSV, serta kebutuhan review provenans. Konfirmasi operator bukan verifikasi independen. Karena catatan workbook lama menyatakan periode itu simulasi, periksa kembali bukti sumber Google Forms sebelum menggunakan data untuk kesimpulan penelitian.

```powershell
python -m etl.preprocess_daily_v3 --confirm-all-actual --output-dir data/private/processed/daily_v3_energy200
```

Volume energi default 200 ml/saset berdasarkan standar tim; nilai dan dasar konversi tercatat dalam ringkasan. Output simulasi dan unclassified kosong (header saja) jika seluruh 798 catatan berada dalam periode aktual terkonfirmasi. Jangan commit file privat.

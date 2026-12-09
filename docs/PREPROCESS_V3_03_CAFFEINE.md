# Tahap 3 dari 3 — Kafein dan pipeline preprocessing-only

Prasyarat: paket 01 dan 02 sudah masuk branch main. Tambahan modul `caffeine_v3.py`, CLI `etl/preprocess_daily_v3.py` dan tes. Tidak mengubah ETL/warehouse lama atau model aktif.

## Kontrak kafein

Empat kolom sumber -> satu kolom `caffeine_total_ml`:

    200 * jumlah porsi kopi + 200 * jumlah porsi teh/cokelat
    + volume standar per saset energi * jumlah saset energi + total ml kemasan/terukur

- Patokan 200 ml kopi dan teh/cokelat tercantum pada pertanyaan 24; volume tersebut estimasi standar, bukan pengukuran pasti. Kuesioner tidak menetapkan ml per saset energi. Parameter `--energy-serving-ml` wajib disepakati jika ingin menghitung baris dengan energi seduhan; jangan menganggap 200 ml sebagai fakta.
- Contoh: kopi 2 porsi, teh 1 porsi, energi 0, kemasan `Kopi 180, Teh 350` menghasilkan 1130 ml.
- Pertanyaan 25 opsional: field benar-benar kosong berarti tidak ada tambahan volume yang dilaporkan di luar pertanyaan 24, sesuai instruksi skip form. Nol internal hanya dipakai untuk komponen penjumlahan ini; bukan pengukuran nol atau imputasi missing umum. Jika salah satu komponen jumlah porsi wajib kosong/tidak pasti, total tetap kosong. Tanda `NaN` yang tertulis bukan skip kosong. Format kemasan memakai integer ml; semua jenis harus dikenali; input ambigu (mis. `>3 porsi`, format kemasan campur teks tak dikenali) ditandai, tidak ditebak atau dijumlah parsial.
- Output ini adalah estimasi volume minuman berkafein (ml), bukan kadar kafein (mg). Jangan menghitung minuman yang sama dua kali. Empat kolom mentah tetap utuh di incoming, tidak ikut output bersih; jejak nomor record dan hash sumber disediakan.

## Instalasi dan pengujian

Pastikan working tree bersih, jalankan `git pull --ff-only origin main`, lalu ekstrak ZIP ke root Tension-dashboard.

```powershell
python -m pytest backend/tests/test_daily_v3_schema.py backend/tests/test_daily_v3_lifestyle.py backend/tests/test_daily_v3_caffeine.py -q
python -m etl.preprocess_daily_v3
```

CLI default input `data/private/incoming/catatan_harian.csv`; output `data/private/processed/daily_v3/`. Tidak membuka PostgreSQL. Folder output baru wajib berada di bawah `data/private/processed/`; batch yang sudah ada tidak ditimpa.

Contoh **hanya jika tim menetapkan 200 ml per saset energi**:

```powershell
python -m etl.preprocess_daily_v3 --energy-serving-ml 200 --output-dir data/private/processed/daily_v3_confirmed
```

Jika keputusan volume berbeda, ganti angka 200. Jika belum disepakati, pertahankan output default dan bawa isu ke validasi.

## Hasil dan batasan

- 40/40 tes baru lulus. Uji pada CSV yang diberikan: 798 masuk dan 798 keluar (684 actual, 114 simulation, 0 unclassified). Tanpa volume standar energi: 35 actual dan 9 simulation memiliki caffeine_total_ml kosong. Uji skenario 200 ml menghasilkan seluruh total terisi; ini pengujian konfigurasi, bukan penetapan volume penelitian.
- 33 konflik merokok (23 aktual dan 10 simulasi) tetap dicatat, tidak dikoreksi otomatis.
- 599 isian kemasan kosong (516 aktual dan 83 simulasi), diperlakukan menurut skip opsional form. Semua nilai mentah tetap ada.
- Tes regresi terpilih: 132 lulus (termasuk 40 tes baru), 5 gagal. Kelima kegagalan berasal dari `test_fruit_binary.py` yang mengharapkan missing buah menjadi Tidak, dan sudah ada pada ZIP asal (diverifikasi ulang: 5 gagal, 22 lulus pada file itu). Tidak mengubah tes/aturan lama dalam paket ini. Bukan klaim semua tes repo lulus.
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
git commit -m "feat(preprocessing): merge caffeine volumes and export separated v3 datasets"
git pull --rebase origin main
git push origin main
```

Periksa output `git status` dan hindari `git add .`, `git add -f`, `git push --force`. ZIP hanya berisi kode, tes dengan fixture buatan dan dokumentasi, tanpa data kesehatan responden. Tidak perlu restart Docker pada tahap preprocessing ini.

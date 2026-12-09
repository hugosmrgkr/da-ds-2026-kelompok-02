# Tahap 2 dari 3 — Aktivitas fisik dan gaya hidup

Prasyarat: paket 01 sudah masuk branch main. Paket ini menambah modul `lifestyle_v3.py` dan tes tanpa menimpa file anggota pertama atau schema lama.

| Kolom hasil | Aturan |
|---|---|
| light_minutes, moderate_minutes, heavy_minutes | Integer menit; angka tanpa satuan = menit, format durasi eksplisit yang didukung parser lama diterima. |
| activity_total_minutes | Jumlah ketiga intensitas hanya jika semuanya tersedia dan total tidak melebihi 1440. |
| sleep_minutes | Parser tidur aktual yang sudah ada, lalu jam dikali 60 dan dibulatkan ke menit terdekat (half-up). 7,5 jam = 450; 450 menit = 450. HH:MM ambigu dan tetap missing. |
| salty_food, fruit, vegetable, smoked, medication | Ya/Tidak, missing tetap kosong. Tidak pada obat tidak membuktikan ketidakpatuhan. |
| smoke_count | Jumlah kali/hari, bukan otomatis batang. |
| sitting, stress | Tidak ada pada form baru; tidak dibuat kolom palsu atau diisi nol. |

Parser tidur mengikuti konfigurasi lama: `TOBA_SLEEP_EXPLICIT_UNITS` dan `TOBA_SLEEP_BARE_NUMERIC_IS_HOURS` default aktif; jangan set ke 0 untuk batch ini. Kode baru tidak mengubah environment atau parser model. Konflik merokok dicatat, nilai asli yang sudah dinormalisasi tetap ada untuk validasi berikutnya. Data aktual dan simulasi revisi sama-sama mengikuti format kuesioner baru.

## Instalasi dan push

Pastikan working tree bersih, jalankan `git pull --ff-only origin main`, lalu ekstrak ZIP ke root Tension-dashboard. Jalankan:

```powershell
python -m pytest backend/tests/test_daily_v3_schema.py backend/tests/test_daily_v3_lifestyle.py -q
python -m backend.app.lifestyle_v3
```

Hasil uji gabungan: 21 tes lulus. Preview CSV yang diberikan: 798 record, 33 penanda konflik merokok (23 aktual, 10 simulasi), tidak ada kesalahan parsing lain. Ini belum merupakan validasi kualitas lengkap.

```powershell
git status --short
git add backend/app/lifestyle_v3.py backend/tests/test_daily_v3_lifestyle.py docs/PREPROCESS_V3_02_LIFESTYLE.md
git diff --cached --stat
git commit -m "feat(preprocessing): normalize activity and lifestyle fields for v3"
git pull --rebase origin main
git push origin main
```

Setelah push sukses, anggota ketiga menarik main sebelum memasang paket 03. Jangan commit CSV privat. Jika ada konflik, jangan force push.

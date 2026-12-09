# Tahap 1 dari 3 — Kontrak CSV harian dan metadata pengamatan

Paket ini menambah `backend/app/survey_schema_v3.py` dan tesnya. File lama tidak ditimpa.

- Validasi header 30 kolom menurut ekspor `catatan_harian.csv`, termasuk urutan dan jumlah field per record.
- Gunakan parser CP2 untuk ID (digit asli dipertahankan), timestamp, tanggal, waktu HH:MM, delapan pembacaan tekanan darah dan konteks pagi/malam.
- Provenans berdasarkan keterangan sheet Catatan workbook batch ini: 28 Okt–2 Des 2026 aktual; 3–8 Des 2026 simulasi. Tanggal lain/invalid diberi label unclassified; tidak ditebak atau dihapus. Aturan ini bukan klasifikasi universal untuk batch berikutnya.
- `source_row` adalah nomor record CSV termasuk header (bukan nomor baris fisik multiline). Isu hanya berisi kode dan nomor record; sumber tidak diubah.

## Instalasi dan push (PowerShell di root Tension-dashboard)

Pastikan working tree bersih, jalankan `git pull --ff-only origin main`, lalu ekstrak ZIP ke root (folder backend dan docs digabung, bukan membuat folder proyek baru). Jangan mengulang ZIP tahap ini setelah tahap selanjutnya.

```powershell
python -m pytest backend/tests/test_daily_v3_schema.py -q
python -m backend.app.survey_schema_v3
```

Hasil uji paket: 10 tes lulus. Preview input yang diberikan: 798 record, actual 684, simulation 114, tidak ada isu parsing kolom inti. Preview hanya mencetak agregat, tidak menulis database/CSV. Jika sumber lokal berbeda, jumlah juga bisa berbeda.

```powershell
git status --short
git add backend/app/survey_schema_v3.py backend/tests/test_daily_v3_schema.py docs/PREPROCESS_V3_01_SCHEMA.md
git diff --cached --stat
git commit -m "feat(preprocessing): add revised 30-column daily survey contract"
git pull --rebase origin main
git push origin main
```

Jika ada konflik hentikan push dan selesaikan konflik tanpa force push. Setelah push sukses, anggota kedua menarik perubahan ini sebelum memasang paket 02. Jangan commit file privat. Profil awal aktual belum diperiksa karena tidak disertakan dalam sumber yang diterima; linkage profil, duplikasi, validasi tekanan darah dan ETL warehouse menyusul.

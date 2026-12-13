# Penerimaan UI CP4

Tanggal: 13 Desember 2026. Status implementasi: siap dipakai secara lokal dan siap direview tim.
Pengujian otomatis tidak menggantikan persetujuan reviewer anggota A1–A4.

| Area | Status dan bukti |
| --- | --- |
| Delapan halaman existing | PASS desktop 1440 px dan mobile 390 px, source sintetis/aktual. |
| Pemisahan sumber | PASS; aktual memakai notebook EDA/H+7, demo memakai model sintetis yang terverifikasi. |
| KPI/filter | PASS; denominator harian/sesi/responden terpisah, filter tidak mengubah metrik eksperimen. |
| Profil/riwayat | PASS; capability detail individu dan otorisasi admin dipatuhi. |
| Risiko/tren | PASS; unit, tiga kelompok merokok, korelasi dan sensitivitas dari backend; bukan klaim kausal. |
| Prediksi | PASS; empat output, tiga hari histori, satu titik D+7; metadata/cutoff/versi/kategori ditampilkan. |
| Pilihan awal | PASS; default ID layak berasal dari eligibility backend; pilihan manual ID tidak layak tetap dipertahankan. |
| Evaluasi | PASS; validation 20 metode dan test 5 metode berasal dari run aktual; macro/per-target/coverage terpisah. |
| Kualitas data | PASS; review berbeda dari invalid/missing, provenance dan status ETL jelas. |
| Null/loading/error | PASS; tidak membentuk angka/plot palsu; hasil stale dibatalkan/dihapus. |
| Auth | PASS; 401 meminta login, 403 membatasi akses, pergantian token membersihkan data tampilan. |
| Privasi bukti UI | PASS; screenshot hanya fixture sintetis; browser actual tidak membuat screenshot/trace. |
| Pengujian numerik aktual | PASS; backend/model dibandingkan dengan notebook, termasuk semua empat target. |
| Review manusia tim | BELUM DICATAT; tidak dianggap otomatis disetujui. |
| Deployment komputer pengguna/Docker image | PERLU DIJALANKAN LOKAL; Docker Engine tidak tersedia pada lingkungan pengerjaan. |

Pengujian frontend terakhir: 36 unit pass, production build pass, 7 browser CP4 pass.
Suite browser lengkap dan uji actual live terakhir tercatat di
[CP4_VERIFICATION.json](CP4_VERIFICATION.json) serta [CP4_HASIL_PERBAIKAN.md](CP4_HASIL_PERBAIKAN.md).

Seluruh angka penelitian berasal dari run yang benar-benar dihasilkan setelah tiga
CSV pengguna diterima. Tidak ada screenshot data kesehatan individu yang dipublikasikan.
Lihat [panduan pengguna](PANDUAN_PENGGUNA.md) untuk penggunaan delapan halaman dan
[MULAI_DI_SINI.md](../MULAI_DI_SINI.md) untuk memasang dua ZIP.

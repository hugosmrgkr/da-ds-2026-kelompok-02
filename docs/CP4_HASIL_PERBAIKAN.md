# Hasil perbaikan Tension / Toba Health Insight — CP4

Tanggal penyelesaian: 13 Desember 2026 (WIB). Dokumen ini mencatat pekerjaan dan
pengujian yang benar-benar dijalankan. Persetujuan reviewer tim, riwayat Git remote,
dan deployment pada komputer pengguna tidak diasumsikan sudah selesai.

## Hasil utama

Proyek telah diintegrasikan dari hasil notebook sampai PostgreSQL, API, dan React.
Tiga CSV yang dikirim pengguna kemudian diproses memakai notebook penelitian asli,
kemudian model H+7 dilatih dengan prosedur notebook modeling asli. Model dan output
aktual dikemas terpisah dari source GitHub. Source final mempertahankan delapan
halaman, eksperimen demo, dan riwayat kontribusi sebelumnya.

Alur aktual yang telah diuji: input formulir → preprocessing → validasi empat berkas
→ PostgreSQL → snapshot dengan provenance → analitik/prediksi H+7 → halaman browser.
Database di komputer pengguna tidak dihubungi atau ditimpa.

## 1. Penyebab masalah dan perbaikannya

| Temuan | Perbaikan |
| --- | --- |
| Frontend memakai jalur model sintetis walaupun API H+7 tersedia | `source_kind` dan capabilities memilih endpoint/model yang sesuai; tidak ada fallback data/model sintetis untuk sumber aktual. |
| CSV notebook selesai tetapi website dapat tetap membaca warehouse lama | Dry-run menyatakan tidak menulis DB; rekonsiliasi memeriksa run/hash/isi/provenance dan memberi langkah berikutnya; load, replay, staging, swap dan rollback diverifikasi. |
| Penanda review tercampur dengan istilah nilai tidak valid/missing | Flag review, kelengkapan pengukuran dan syarat H+7 dipisahkan. Field yang tidak dikumpulkan pada form final tidak diperlakukan sebagai kegagalan preprocessing. |
| Respons H+7 belum lengkap untuk grafik | Ditambahkan histori, pengamatan terakhir, pengamatan D+7 bila tersedia, perubahan yang diprediksi, dan error aktual dengan syarat label sudah ada. |
| Histori dapat berisi pasangan BP yang tidak logis | Riwayat dengan nilai nonfinite/nonpositif atau SBP≤DBP ditolak; tidak ditukar, diklip atau diisi angka buatan. |
| ID default pada data aktual tidak layak, meskipun ada responden layak | Metadata khusus admin menghitung eligibility tanpa inferensi; UI memilih ID layak pertama dan tetap mempertahankan pilihan manual ID lain. |
| Model demo terpasang memakai fingerprint preprocessing lama | Release sintetis baru benar-benar dilatih di `models/demo_cp4`; guard hash tetap aktif dan artefak historis tidak ditimpa. |
| Versi scikit-learn model dapat berbeda dengan serving | Runtime demo dan aktual dipisah/dipin; model yang menimbulkan warning ketidakcocokan versi ditolak. |
| Compose bergantung pada hostname container/jaringan komputer lama | Koneksi memakai service `db`, project lokal stabil dan model mount yang benar; stack aktual baru dipisahkan dari demo. |
| Tes lama menilai jawaban kosong sebagai `Tidak` atau bergantung pada `.git` | Tes diselaraskan dengan kontrak missing=null, memeriksa Git ignore pada repo sementara, serta menguji artefak evaluasi terbaru tanpa mengubah bukti historis. |
| Script ZIP belum menolak semua output privat | Filter diperluas ke folder PRIVAT, CSV penelitian, database/backup, credential, model aktual dan artefak browser privat. |

## 2. Verifikasi data aktual

Input pengguna: `catatan_harian.csv`, `hasil_preprocessing_final.csv`, dan `form_awal.csv`.
Notebook preprocessing asli menjalankan 75 cell kode. Nilai dan urutan 30 kolom pada
798 baris hasil reproduksi persis sama dengan CSV hasil preprocessing unggahan.
Perbedaan byte hanya akhir baris CRLF pada unggahan versus LF pada hasil notebook.
Karena hash mengikuti byte, empat keluaran hasil reproduksi dikemas sebagai satu set
yang cocok; CSV unggahan asli tidak diubah.

| Ukuran batch | Hasil |
| --- | ---: |
| Profil | 19 |
| Catatan harian | 798 |
| Tanggal pengamatan | 42 |
| Sesi pagi/malam dengan bacaan lengkap | 1.596 |
| Catatan berflag perlu ditinjau | 143 |
| Konflik merokok | 10 |
| Konflik timestamp | 60 |
| Ketidakkonsistenan | 67 |
| Outlier | 81 |

Flag dapat bertumpuk; angka per flag tidak dijumlahkan menjadi jumlah baris unik.
Review bukan instruksi membuang seluruh catatan. Konflik merokok memengaruhi view
variabel merokok; konflik timestamp dapat menolak histori H+7. Semua 798 catatan
hasil preprocessing tetap disimpan.

Loader pada PostgreSQL 16.2 terisolasi menghasilkan `LOADED`, lalu `ALREADY_LOADED`
saat diulang. Pembacaan ulang mempertahankan jumlah, isi, fingerprint dan provenance.
Notebook EDA asli menjalankan 80 cell kode dan menghasilkan 38 CSV/29 gambar privat.
Backend dibandingkan terhadap output notebook pada 1.306 pemeriksaan agregat;
semuanya cocok dalam toleransi 1e-6 sesuai pembulatan ekspor CSV.

Analisis sensitivitas periode sumber 3 Desember 2026 kini terikat pada tuple hash
batch yang sudah diverifikasi, bukan hanya timestamp run. Aturan ini tidak otomatis
diberlakukan ke dataset lain.

## 3. Model aktual dan makna H+7

Notebook modeling asli menjalankan 34 cell kode. Seluruh pilihan fitur, protokol
split, kandidat, selection validation, refit, serta aturan kategori dipertahankan.

- Input API mengikuti 25 kolom pipeline notebook; model Ridge terpilih menggunakan
  delapan fitur BP historis melalui transformer yang sudah fitted.
- Empat target berurutan: SBP pagi, DBP pagi, SBP malam, DBP malam; seluruhnya mmHg.
- Histori: D−2, D−1, D berturut-turut. Forecast: satu titik pada D+7.
- Origin batch ini: 8 Desember 2026. Cutoff: 9 Desember 2026 00.00 WIB.
- Target forecast: 15 Desember 2026. Tanggal target mengikuti data, bukan tanggal browser dibuka.
- Tidak ada nilai buatan D+1..D+6 atau interval ketidakpastian yang tidak disediakan model.

| Hasil eksperimen yang direproduksi | Nilai |
| --- | ---: |
| Kandidat validation | 20 (18 ML + 2 baseline) |
| Metode yang benar-benar dievaluasi pada testing | 5 |
| Pasangan training | 190 |
| Pasangan validation | 76 |
| Refit untuk evaluasi test | 380 |
| Pasangan test | 53 pada 19 responden |
| Cakupan test | 53/133 catatan target (39,85%) |
| Model terpilih berdasarkan validation | Ridge alpha=100, BP historis |
| Macro MAE validation Ridge | 4,459143 mmHg |
| Macro MAE test Ridge | 3,227583 mmHg |
| Macro RMSE test Ridge | 4,201725 mmHg |
| Macro R² test Ridge | 0,853765 |
| Macro MAE test Mean3 | 3,137579 mmHg |

Mean3 memiliki MAE test sedikit lebih rendah; pemilihan model tetap berdasarkan
validation, bukan diubah setelah melihat test. Refit forecast operasional terpisah
dari refit untuk evaluasi test. R² bukan persentase akurasi klinis.

Pada origin ini, 2/19 responden memenuhi syarat. Pemeriksaan API untuk semua ID
menemukan 17 penolakan `TIMESTAMP_CONFLICT`. Aplikasi menjelaskan penyebab tersebut,
bukan menghapus flag atau menebak timestamp agar semuanya menghasilkan angka.
Pengamatan D+7 belum tersedia, sehingga kolom error aktual tetap kosong.

Loader memverifikasi semua artefak pada manifest, paket runtime, sumber, pipeline,
urutan fitur, dan target. Tes parity memakai data aktual yang dimuat ke PostgreSQL:
25 fitur pada window historis, set responden eligible, empat hasil forecast, tanggal,
dan kategori sesuai dengan keluaran notebook hingga toleransi 1e-10.

## 4. Frontend dan akses

Delapan halaman tetap aktif: Dashboard, Data Partisipan, Analisis Faktor Risiko,
Tren Tekanan Darah, Prediksi Tekanan Darah, Evaluasi Model, Laporan & Ringkasan,
dan Kelola Data. Tema/sidebar/filter/Plotly dipertahankan. Profil aktual minimal
serta data individu hanya tersedia pada jalur admin yang telah diotorisasi.

KPI menyebut grain/denominator. Tidur dan aktivitas aktual memakai menit, kafein
adalah volume minuman mL, frekuensi merokok mengikuti unit sumber. Kategori aktual
berasal dari backend; batas lama demo tidak diterapkan ke kategori aktual.
`null`, input kosong, NaN, infinity, serta state kosong/error tidak diubah menjadi nol.
Permintaan lama dibatalkan dan hasil prediksi ditolak jika konteks ID/batch/model
berubah. Token tetap berada pada sessionStorage, bukan URL atau localStorage baru.

Uji sistem aktual membuktikan anonymous HTTP 401, viewer HTTP 403, admin HTTP 200;
API aktual, evaluasi, readiness dan forecast; delapan halaman desktop/mobile 390 px,
empat target pada grafik D+7, dan nol error JavaScript/overflow. Tidak ada screenshot
atau trace yang menyimpan data aktual individu. Screenshot pengembangan hanya
menggunakan fixture sintetis dan tidak ikut dalam source ZIP.

## 5. Pengujian dan bukti

Hasil suite final dimuat dari ringkasan verifikasi terpisah pada
`docs/CP4_VERIFICATION.json`. Angka tes di bawah diisi dari eksekusi aktual, bukan
laporan CP3 lama. Pengujian PostgreSQL menggunakan server disposable 16.2 yang
terpisah dari database pengguna.

| Pemeriksaan | Hasil |
| --- | --- |
| Suite backend lengkap pada PostgreSQL 16.2 | **558 passed, 0 failed, 2 skipped**; sekitar 299 detik. |
| H7/API/security setelah pembaruan metadata kelayakan | **80 passed, 1 skip opt-in**; parity privat dijalankan terpisah dan lulus. |
| Setup lokal, pengemasan, dan kebersihan source setelah perubahan terakhir | **40 passed**, tanpa kegagalan. |
| Analitik notebook, RuntimeWarning dijadikan error | **9 passed**. |
| Unit frontend final | **36 passed**. |
| Build frontend final | **PASS**. |
| Browser sistem, PostgreSQL → ETL → API → React | **28 passed**, tanpa kegagalan. |
| Model aktual terhadap notebook dan PostgreSQL | **PASS**, seluruh empat forecast sesuai hingga 1e-10. |
| Analitik aktual terhadap notebook EDA | **1.306 pemeriksaan cocok**, tanpa mismatch. |
| Browser dengan API/data aktual | **8 halaman desktop + 8 mobile**, empat output, ID default layak, nol error JavaScript/overflow. |
| Audit source saat pengemasan | **BERSIH**; tidak memeriksa riwayat remote. |
| Ekstrak dua ZIP, konfigurasi stdlib, replay dan validasi seluruh artefak model | **PASS** pada folder instalasi baru; credential dibuat lokal, tidak dikemas. |

Dua skip pada suite lengkap adalah modul API v1 yang telah dihentikan dan parity
privat yang memang opt-in. Parity privat kemudian sudah dijalankan secara eksplisit
menggunakan data/model aktual dan lulus. Suite terfokus saling beririsan; jumlahnya
tidak dijumlahkan sebagai jumlah test case unik.


Perintah pengujian dapat dijalankan kembali setelah dependency dan PostgreSQL uji
tersedia. Guard PostgreSQL menerima `localhost`/`127.0.0.1` dengan database
`toba_cp2_test`, sehingga tidak diarahkan ke database produksi.

```powershell
python -m pip install -r backend/requirements-cp3.txt
python -m pytest backend/tests -q
Set-Location frontend
npm ci
npm test
npm run build
# Setelah API/warehouse uji aktif dan browser terpasang:
npm run test:browser
```

Untuk suite H+7 gunakan environment terpisah dengan `requirements-h7.txt` bersama
requirements pengujian. Runtime model sintetis dan aktual tidak digabung dalam satu
image serving. Pengujian parity privat adalah opt-in dan hanya dijalankan pada
input/model lokal yang sesuai.

## 6. Cara menggunakan hasil

Ikuti [MULAI_DI_SINI.md](../MULAI_DI_SINI.md). ZIP source disiapkan untuk working copy
GitHub, sementara ZIP data/model diekstrak ke dalam root proyek untuk pemakaian lokal.
`configure_local_h7.py` memeriksa batch dan hash sebelum menulis konfigurasi lokal;
script tidak unpickle model, tidak mencetak token, mempertahankan credential yang
sudah ada, dan menolak token/file yang tidak konsisten. `start_main.ps1 -H7
-LoadNotebook` memuat hanya ke warehouse kosong atau memverifikasi batch yang sama.

Stack demo: project `tension-dashboard`, port 8080. Stack aktual baru: project
`tension-h7`, port 8090. Untuk memakai volume aktual lama, pilih project lama secara
sadar melalui parameter script dan ikuti rekonsiliasi/backup/staging bila mengganti batch.

## 7. Batas yang masih berlaku

- Docker Engine tidak tersedia di lingkungan pengerjaan; konfigurasi diperiksa,
  sedangkan PostgreSQL/API/build React/browser diuji langsung. Build image Docker,
  script PowerShell di Windows, dan volume pengguna perlu dijalankan di komputer pengguna.
- Bukti ini menunjukkan konsistensi teknis, bukan verifikasi independen keaslian
  sumber atau validasi klinis. Sampel kecil dan pengukuran berulang membatasi generalisasi.
- Model tidak memprediksi semua responden ketika riwayat tidak memenuhi syarat.
  Untuk target yang mengikuti data baru, jalankan preprocessing/model kembali secara benar.
- Tidak ada commit, push, perubahan branch/remote, PR, atau penulisan ke database
  aktif pengguna. Riwayat Git remote tidak bisa diaudit dari ZIP tanpa `.git`.
- Build sukses dengan peringatan ukuran bundle Plotly sekitar 5 MB; optimasi bundle
  bukan penghambat fungsi yang telah diuji. Warning dependency test host dicatat,
  tidak disembunyikan sebagai hasil PASS pada uji yang sebenarnya gagal.

## 8. Integritas notebook penelitian

Ketiga notebook final dalam source memiliki byte identik dengan ZIP awal:

- `data_eda_toba_health_insight_final.ipynb`: `26bc8e9b2d9100c8fb564fd1c5e64247c2398c3e3771fe495f8e2be1bce3ccfb`
- `data_modeling_toba_health_insight_final.ipynb`: `d38d50119b23230e13e141fbbcc1cff1aa7bb077ca5465367b190a3b066d5908`
- `data_preprocessing_toba_health_insight_final.ipynb`: `46cd45b6bb19b765ea439529fce3547b03965ed8f9326802d593280724965e7c`

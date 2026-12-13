# Tension CP4 — Revisi 2

## Perubahan tampilan

- Dashboard utama menampilkan ringkasan profil usia dan kebiasaan merokok, disertai tautan ke analisis lengkap.
- Halaman faktor risiko dibagi menjadi empat bagian: profil; merokok; aktivitas, tidur dan konsumsi; konteks pengukuran dan hubungan antar faktor. Grafik batang horizontal menggunakan tinggi plot konsisten dan pasangan kartu menggunakan grid yang meregang sama tinggi; pada layar sempit satu kolom. Tabel rinci dibuka melalui detail, bukan memenuhi kartu secara permanen.
- Tambahan visual: kelompok umur dan jenis kelamin; pola merokok per responden, kondisi merokok per hari, frekuensi per hari dan selisih pada orang yang sama; durasi tidur, total serta intensitas aktivitas, volume kafein, pola makan, obat, kalender; perbandingan konteks sebelum sesi dan heatmap korelasi. Rincian dan sensitivitas tetap tersedia.
- Grafik kelompok menampilkan rerata per responden, kemudian rerata kelompok; tidak memberi bobot lebih besar kepada orang dengan lebih banyak catatan. Tooltip/tabel menunjukkan denominator. Grafik harian, sesi, dan ringkasan utama tetap menggunakan kontrak EDA yang telah ada.

## Definisi kelompok dan batas inferensi

Kategori pola merokok baru dihitung dari seluruh batch sebelum filter tanggal. Jawaban harian konflik tidak digunakan dalam penentuan persentase hari valid yang melaporkan `Ya`: 0%, >0–50%, >50%. Pada batch ini masing-masing berisi 10, 4, dan 5 orang. Ini kategori deskriptif penelitian, bukan definisi medis perokok atau status seumur hidup. Kelompok EDA harian yang lama tetap mengikuti riwayat pelaporan asli; konflik harian dikeluarkan dari analisis merokok. Frekuensi pada hari merokok dikelompokkan 1–3, 4–6, 7–9 dan ≥10 kali/hari. Tidur dikelompokkan <6, 6–<7, 7–<9 dan ≥9 jam. Aktivitas per intensitas memakai 0, >0–30, >30–60, >60 menit. Data asli dan rincian EDA tidak diubah.

Rerata kelompok dan korelasi bersifat deskriptif, bukan bukti sebab-akibat atau diagnosis. Kelompok dengan sedikit responden harus dibaca hati-hati. Volume minuman berkafein bukan dosis kafein; variabel stres dan waktu duduk tidak dikumpulkan dalam batch ini.

## Prediksi H+7

Semua 19 responden bisa dipilih dan diperiksa. Status kelayakan awal menunjukkan apakah ketiga hari histori berturut-turut, empat rerata BP lengkap, waktu masuk akal, cutoff, dan release model cocok. Untuk responden yang belum layak, panel menunjukkan alasan dan tanggal histori bermasalah, termasuk waktu pengisian dan sesi jika terjadi konflik timestamp. Tabel seluruh responden dapat dibuka. Hasil prediksi yang sah berada pada kartu tersendiri agar tidak memperpanjang kartu formulir.

- 798 catatan, 19 profil, 42 tanggal. Terdapat 143 baris review, 60 konflik timestamp pada keseluruhan batch.
- Pada 6–8 Desember 2026 terdapat 57 catatan; 23 ditandai konflik timestamp. Semua pembacaan BP pada 57 catatan tersebut lengkap. Sumber notebook asli menyatakan histori/label dengan konflik waktu tidak boleh dipakai untuk ML.
- 2 dari 19 responden layak pada D=8 Desember 2026. 17 tidak layak karena konflik waktu. Target adalah **15 Desember 2026**, satu hari target dengan empat nilai, bukan tujuh nilai harian atau tujuh hari sejak komputer dibuka.
- Jangan menghapus flag, mengisi waktu fiktif, atau mengubah hash untuk memaksa prediksi. Konfirmasi sumber waktu yang benar kepada pengumpul data; jalankan preprocessing dan modeling ulang serta prosedur ETL batch baru setelah koreksi terverifikasi.

## Akses lokal dan instalasi

`start_main.ps1 -H7 -LocalAccess` mengaktifkan overlay lokal eksplisit. Hanya port localhost yang dipublikasi; proxy mengecek host dan origin request API dan meneruskan token admin secara internal, tanpa menaruh token di bundle JS atau URL browser. Script memeriksa hash token dan melakukan pemeriksaan HTTP 200 setelah startup. Token tetap privat dan diperlukan untuk perlindungan backend, mode token biasa dan deployment. Mode lokal cocok hanya untuk komputer pribadi/tepercaya karena semua pengguna dan proses lokal memiliki akses administratif. Jalankan tanpa `-LocalAccess` untuk mengembalikan login biasa. Jangan masukkan overlay lokal ke deployment production.

ZIP revisi berisi source saja; gunakan bundle lokal sebelumnya. File `.env`, `data/private`, dan database lama tidak diganti. Model, manifest, kontrak fitur, serta aturan validasi H+7 tetap sama, sehingga tidak perlu retraining/ETL ulang untuk batch yang telah aktif.

## Verifikasi revisi

- Pengujian terfokus notebook analytics, H+7, dan metadata API: 37 lulus, 1 dilewati (paritas model privat opt-in). Termasuk regresi kategori merokok dan status seluruh responden.
- Pembacaan batch aktual via validator ETL, statistik analitik dan aturan kelayakan langsung dari snapshot CSV: 798 catatan, 19 profil, 2 layak, 17 belum layak dan 23 histori konflik. Seluruh 37 file artefak model sesuai hash manifest. Model tidak dilatih ulang dan tidak dimuat untuk inferensi pada revisi ini.
- Parser TypeScript: sintaks JSX/JS berubah lolos. Parser PostCSS: CSS lolos. YAML Compose lolos parser.
- **Batas verifikasi:** npm registry tidak dapat diakses (DNS/EAI_AGAIN) pada lingkungan revisi; build Vite dan browser suite belum dijalankan ulang. Docker, Nginx runtime, dan PowerShell Windows tidak tersedia untuk uji end-to-end lokal; startup memiliki pemeriksaan proxy HTTP. Pengujian build, model dan ETL revisi sebelumnya tidak dianggap sebagai pengujian runtime revisi ini.

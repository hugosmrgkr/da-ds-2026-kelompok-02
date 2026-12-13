# Rilis publik CP4

## Persetujuan dan paket lokal

Tinjau `data/private/cp4-public-candidate/REVIEW.md`, pratinjau loopback, paket kandidat, dan bukti paritas secara privat. Tim dan dosen atau pihak berwenang menyetujui byte kandidat yang sama, daftar agregat, serta hasil pemeriksaan pengungkapan. Operator mencocokkan catatan persetujuan dengan dokumen sumber dan memverifikasi identitas serta kewenangan pemberi persetujuan melalui kanal yang disepakati.

Simpan catatan JSON yang sah di bawah `data/private`. Catatan ini merujuk pada bukti yang dapat diperiksa operator.

| Field | Nilai |
|---|---|
| `record_version` | `1` |
| `decision` | `approved_for_publication`, hanya setelah keputusan sah |
| `scope` | `cp4_public_v1` |
| `candidate_sha256` | SHA-256 byte `candidate.json` yang diperiksa |
| `release_id` | ID baru yang unik |
| `disclosure_review` | ID review privasi yang boleh tampil publik |
| `team_approval_reference` | Referensi keputusan tim |
| `authority_approval_reference` | Referensi keputusan dosen atau pihak berwenang |
| `approved_on` | Tanggal keputusan dalam format `YYYY-MM-DD` |

Jalankan dari root repository setelah memperoleh SHA-256 catatan melalui kanal terotorisasi.

```powershell
python -m scripts.prepare_cp4_release --approval "data/private/<catatan-sah>.json" --approval-sha256 "<SHA-256-catatan>"
```

Alat memeriksa kedua pin, bentuk catatan, isi agregat, dan kecocokan skema. Keabsahan persetujuan tetap diverifikasi oleh operator. Output berada di `data/private/cp4-public-release/<release_id>/`. Hanya `release.json` dan `release.sha256` yang dihasilkan. Kandidat asli, catatan persetujuan, dan bukti privat tetap tersedia untuk peninjauan. ID yang sudah dipakai ditolak.

## Konfigurasi Render

Gunakan satu Web Service ber-runtime Docker, build context root repository, Dockerfile Path `./Dockerfile.render`, dan Health Check Path `/health`. `PORT` dipasok Render. Gunakan database Neon yang khusus menyimpan data sintetis operasional hosting. Warehouse penelitian tidak diperlukan untuk menyajikan agregat.

| Environment | Nilai |
|---|---|
| `DATABASE_URL` | Connection string Neon untuk warehouse sintetis dengan TLS |
| `ADMIN_TOKEN_SHA256` | SHA-256 token admin aktif |
| `VIEWER_TOKEN_SHA256` | SHA-256 token viewer aktif, berbeda dari hash admin |
| `CORS_ORIGINS` | Origin HTTPS yang diizinkan, atau default `RENDER_EXTERNAL_URL` bila memakai domain Render |
| `PUBLIC_DEMO_ACCESS` | `true` |
| `PUBLIC_CP4_ENABLED` | `true` |
| `PUBLIC_CP4_FIXTURE` | Kosong atau `false` |
| `PUBLIC_CP4_RELEASE_PATH` | `/etc/secrets/cp4-public-release.json` |
| `PUBLIC_CP4_RELEASE_SHA256` | Isi `release.sha256` dari byte file yang dipasang |
| `RATE_LIMIT_PER_MINUTE` dan `AUTH_FAIL_LIMIT_PER_MINUTE` | Opsional. Default 240 permintaan dan 10 kegagalan autentikasi per menit |

Entry point menetapkan `APP_ENV=production`, `AUTH_MODE=token`, `ALLOW_ACTUAL_DATA_VIEW=false`, dan `ENABLE_IMPORT=false`. Sebagai operator, pasang hanya `release.json` yang disetujui melalui **Secret Files** dengan nama `cp4-public-release.json`. Pastikan byte pada Render cocok dengan pin, termasuk akhir baris. Kandidat, catatan persetujuan, bukti privat, notebook, data mentah, dan model penelitian disimpan di luar image. JSON fixture CP4 hanya tersedia di target Docker `test-fixture` untuk pengujian lokal. Target produksi adalah target bawaan. [Secret Files Render](https://render.com/docs/configure-environment-variables) · [Koneksi Neon](https://neon.com/docs/connect/connect-from-any-app)

## Verifikasi token operator

Periksa hash efektif dari pengaturan service dan environment group yang terkait dengan deploy aktif. Pada terminal privat, jalankan perintah di bawah dan masukkan token asli serta hash melalui prompt tersembunyi. Hanya status kecocokan yang tampil. Ulangi dengan pasangan token dan hash viewer.

```powershell
python -c "import getpass,hashlib,hmac,re; t=getpass.getpass('Token aktif: ').strip(); h=getpass.getpass('Hash efektif di Render: '); print('MATCH' if t and re.fullmatch(r'[0-9a-f]{64}',h) and hmac.compare_digest(hashlib.sha256(t.encode()).hexdigest(),h) else 'MISMATCH')"
```

Masukkan token lewat UI pada browser privat. Gunakan panel Network untuk memeriksa status `GET /api/admin/session` tanpa menyalin request header atau mengekspor HAR. Admin valid mendapat `200`, viewer valid `403`, dan token salah `401`. `429` berarti batas percobaan tercapai dan operator menunggu sesuai `Retry-After`. Setelah logout, Kelola Data kembali terkunci dan entri token hilang dari `sessionStorage`.

## Deploy dan rollback manual

1. Setelah persetujuan dan konfigurasi selesai, pilih commit yang ditinjau lalu mulai deploy secara manual. Pertahankan database Neon untuk data sintetis hosting.
2. Periksa `/health` dan `/api/public/v1/meta` secara terpisah. Metadata publik harus menyatakan `available=true`, ID rilis yang dipasang, dan `source_kind=approved_aggregate`. Health DB yang sehat tidak menunjukkan bahwa paket agregat sudah aktif.
3. Buka halaman publik tanpa token. Cocokkan `/api/public/v1/eda` dengan 19 responden, 798 catatan harian, 1.596 sesi, dan 42 hari. Cocokkan evaluasi dengan paket terverifikasi dan label ilustrasi H+7. Jalankan verifikasi admin dan viewer, kemudian cek log cold start serta RAM.
4. Jika paket gagal, kembalikan pasangan file dan pin yang terakhir lulus. Jika kode gagal, pilih deploy sebelumnya yang sudah diverifikasi dan periksa kembali konfigurasi efektif, karena konfigurasi deploy dan environment group dapat berbeda saat rollback. Jika rilis penelitian perlu segera ditarik, lepaskan path dan pin rilis sambil mempertahankan mode CP4 agar UI menampilkan status kosong. Rollback ini tidak memulihkan atau mereset isi Neon. [Rollback Render](https://render.com/docs/rollbacks)

## Staging manual

Tinjau `git status --short` dan `git diff --cached --name-only` sebelum staging. Daftar eksplisit berikut hanya mencakup perubahan source, dokumentasi, dan fixture sintetis untuk pengujian.

```powershell
$cp4Files = @(
  'Dockerfile.render', 'Dockerfile.render.dockerignore'
  'backend/app/main.py', 'backend/app/security.py', 'backend/app/public_release.py'
  'backend/tests/test_prepare_cp4_release.py', 'backend/tests/test_public_cp4_release.py'
  'deploy/render_app.py', 'deploy/public_cp4_fixture.json'
  'docs/CP4_PUBLIC_RELEASE_RUNBOOK.md'
  'frontend/src/App.jsx', 'frontend/src/lib/api.js', 'frontend/src/components/Common.jsx'
  'frontend/src/components/cp4/H7Evaluation.jsx', 'frontend/src/components/cp4/H7Prediction.jsx'
  'frontend/src/components/cp4/NotebookPages.jsx', 'frontend/src/components/cp4/PublicPages.jsx'
  'frontend/src/components/prediction/PredictionCharts.jsx'
  'frontend/tests/dashboard.test.mjs', 'frontend/tests/browser/public_cp4.spec.js'
  'scripts/prepare_cp4_release.py', 'scripts/preview_cp4_candidate.py'
)
git add -- @cp4Files
git diff --cached --check
git diff --cached --name-only
git commit -m "feat(cp4): add publication-gated aggregate release"
git push origin main
```

Jalankan commit dan push hanya setelah daftar staged cocok dan pemilik proyek mengizinkannya. Jika service terhubung ke auto-deploy, verifikasi pengaturannya di Render sebelum push untuk menjaga deployment tetap manual.

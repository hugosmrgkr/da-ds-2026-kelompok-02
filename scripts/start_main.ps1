# Start the local stack. -Demo loads the included fixture into an EMPTY database only.
# The existing deployment remains -p tension-dashboard; H7 gets a separate default project.
param([switch]$Demo, [switch]$H7, [switch]$LoadNotebook, [switch]$LocalAccess, [string]$ProjectName = '', [int]$Port = 0)

$ErrorActionPreference = 'Stop'
if ($LocalAccess -and -not $H7) { throw '-LocalAccess hanya untuk H7 di komputer pribadi.' }
if ($Demo -and $H7) { throw 'Pilih -Demo atau -H7; keduanya memakai sumber berbeda.' }
if ($LoadNotebook -and -not $H7) { throw '-LoadNotebook hanya digunakan bersama -H7.' }
if (-not $ProjectName) { $ProjectName = $(if ($H7) { 'tension-h7' } else { 'tension-dashboard' }) }
if ($Port -eq 0) { $Port = $(if ($H7) { 8090 } else { 8080 }) }
if ($Port -lt 1024 -or $Port -gt 65535) { throw 'Port harus berada pada 1024..65535.' }
$savedWebPort = $env:WEB_PORT
$savedLocalToken = $env:CP4_LOCAL_ADMIN_TOKEN
$env:WEB_PORT = "$Port"
$mainRoot = Split-Path -Parent $PSScriptRoot
Push-Location $mainRoot
try {
    if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
    $compose = @('compose', '-p', $ProjectName, '-f', 'compose.yaml')
    if ($H7) { $compose += @('-f', 'compose.cp4-h7.yaml') }
    if ($LocalAccess) {
        $tokenLine = Get-Content -LiteralPath 'data/private/access_tokens.txt' | Where-Object { $_ -match '^ADMIN_TOKEN=' } | Select-Object -Last 1
        if (-not $tokenLine) { throw 'Token privat belum ada; jalankan configure_local_h7.py.' }
        $localToken = ($tokenLine -split '=', 2)[1].Trim()
        if ($localToken -notmatch '^[A-Za-z0-9_-]{43}$') { throw 'Format token lokal tidak sesuai; jalankan konfigurator.' }
        $hashLine = Get-Content -LiteralPath '.env' | Where-Object { $_ -match '^CP4_H7_ADMIN_HASH=' } | Select-Object -Last 1
        $hasher = [System.Security.Cryptography.SHA256]::Create()
        try { $digest = ([BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($localToken)))).Replace('-', '').ToLowerInvariant() }
        finally { $hasher.Dispose() }
        if (-not $hashLine -or $digest -ne ($hashLine -split '=', 2)[1].Trim()) { throw 'Token lokal tidak cocok dengan hash .env.' }
        $env:CP4_LOCAL_ADMIN_TOKEN = $localToken
        $compose += @('-f', 'compose.cp4-local-access.yaml')
        Write-Output 'Mode akses lokal otomatis: hanya localhost, semua pengguna komputer ini dapat mengakses data. Jangan gunakan untuk hosting.'
    }
    & docker @compose up --build -d --wait db backend frontend
    if ($LASTEXITCODE -ne 0) { throw 'Main stack build/start failed; inspect Docker logs.' }
    # Ask the running API inside Docker, so WEB_PORT changes do not break verification.
    & docker @compose exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=5)"
    if ($LASTEXITCODE -ne 0) { throw 'API belum sehat; periksa docker compose logs backend.' }
    if ($H7) {
        if ($LoadNotebook) {
            & docker @compose --profile tools run --build --rm maintenance python -m etl.import_data --source-kind actual --dry-run
            if ($LASTEXITCODE -ne 0) { throw 'Validasi notebook gagal; tidak ada data ditulis.' }
            & docker @compose --profile tools run --rm maintenance python -m etl.import_data --source-kind actual --write-notebook
            if ($LASTEXITCODE -ne 0) { throw 'Warehouse tidak kosong/berbeda atau input tidak cocok. Jalankan rekonsiliasi dan prosedur backup/staging, bukan penggantian paksa.' }
        }
        if ($LocalAccess) {
            # Verify the browser-facing local proxy without logging any personal data or token.
            $ok = $false
            for ($attempt = 0; $attempt -lt 3 -and -not $ok; $attempt++) {
                try {
                    $response = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/meta" -UseBasicParsing -TimeoutSec 45
                    $ok = ($response.StatusCode -eq 200)
                } catch { if ($attempt -lt 2) { Start-Sleep -Seconds 2 } }
            }
            if (-not $ok) { throw 'Proxy akses lokal belum terverifikasi. Gunakan start_main.ps1 -H7 untuk kembali ke login token.' }
            Write-Output 'Stack H+7 siap. Akses lokal terverifikasi HTTP 200; buka localhost langsung tanpa memasukkan token.'
        }
        else { Write-Output 'Stack H+7 siap. Buka website dan masuk dengan token admin.' }
        Write-Output "Website: http://localhost:$Port | project: $ProjectName (volume terpisah dari demo)."
        return
    }
    $metaText = & docker @compose exec -T backend python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/api/meta', timeout=10).read().decode())"
    if ($LASTEXITCODE -ne 0) {
        if ($Demo) { throw 'Sumber tidak dapat diverifikasi. Muat demo hanya pada database kosong dengan AUTH_MODE=off.' }
        Write-Output 'API siap dan memerlukan autentikasi. Masuk melalui website menggunakan token yang sudah dikonfigurasi.'
        return
    }
    $mainMeta = $metaText | ConvertFrom-Json
    if ($Demo -and $mainMeta.warehouse_empty) {
        & docker @compose --profile tools run --build --rm maintenance python -m etl.import_data --synthetic --commit --summary
        if ($LASTEXITCODE -ne 0) { throw 'Pemuatan demo gagal; database tidak diganti secara paksa.' }
        $metaText = & docker @compose exec -T backend python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/api/meta', timeout=10).read().decode())"
        if ($LASTEXITCODE -ne 0) { throw 'Pemeriksaan data setelah ETL gagal.' }
        $mainMeta = $metaText | ConvertFrom-Json
    }
    if ($mainMeta.warehouse_empty) {
        Write-Output 'Stack siap, warehouse kosong. Gunakan -Demo untuk contoh sintetis, atau ikuti MULAI_DI_SINI.md untuk memuat hasil notebook aktual.'
    } elseif ($mainMeta.source_kind -eq 'synthetic') {
        $modelText = & docker @compose exec -T backend python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/api/model/baseline', timeout=20).read().decode())"
        if ($LASTEXITCODE -ne 0) { throw 'Pemeriksaan model demo gagal.' }
        $mainModel = $modelText | ConvertFrom-Json
        if (-not $mainModel.available -or $mainModel.warehouse_batch_match -ne $true) {
            throw 'Application is running, but model/batch verification is incomplete. Do not auto-import or edit hashes.'
        }
        Write-Output "Verified synthetic warehouse: $($mainMeta.participants) profiles / $($mainMeta.daily_records) daily / $($mainMeta.session_records) sessions."
    } else {
        Write-Output 'Actual/restricted source: keep data access restrictions; do not replace with simulation.'
    }
    Write-Output "Main application: http://localhost:$Port | API docs: http://localhost:$Port/api/docs | project: $ProjectName"
} finally {
    Pop-Location
    if ($null -eq $savedLocalToken) { Remove-Item Env:CP4_LOCAL_ADMIN_TOKEN -ErrorAction SilentlyContinue }
    else { $env:CP4_LOCAL_ADMIN_TOKEN = $savedLocalToken }
    if ($null -eq $savedWebPort) { Remove-Item Env:WEB_PORT -ErrorAction SilentlyContinue }
    else { $env:WEB_PORT = $savedWebPort }
}

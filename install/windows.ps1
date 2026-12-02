# Встановлення на Windows 10/11. Запускає Claude Code за інструкцією INSTALL.md.
# Вручну з теки набору:   powershell -ExecutionPolicy Bypass -File install\windows.ps1
# Відеокарту визначає само: з NVIDIA розпізнавання мовлення йде на відеокарті, з AMD чи Intel — на процесорі.
# -Cpu — примусово поставити версію для процесора.
param([switch]$Cpu)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$root = Split-Path -Parent $PSScriptRoot

function Works($cmd, $arg) {
    try { & $cmd $arg *> $null; return ($LASTEXITCODE -eq 0) } catch { return $false }
}
function RefreshPath {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Winget($id) {
    winget install -e --id $id --accept-source-agreements --accept-package-agreements
    RefreshPath
}

Write-Host "1/5 ffmpeg" -ForegroundColor Cyan
if (-not (Works ffmpeg "-version")) { Winget "Gyan.FFmpeg" }

Write-Host "2/5 Python" -ForegroundColor Cyan
if (-not ((Works python "--version") -or (Works py "--version"))) { Winget "Python.Python.3.12" }
$py = if (Works python "--version") { "python" } elseif (Works py "--version") { "py" } else { $null }
if (-not $py) { throw "Python встановлено, але цей термінал його ще не бачить. Відкрий новий термінал і запусти встановлення ще раз." }
& $py -m pip install --upgrade numpy

Write-Host "3/5 Node.js (для графіки HyperFrames)" -ForegroundColor Cyan
if (-not (Works node "--version")) { Winget "OpenJS.NodeJS.LTS" }

Write-Host "4/5 whisper.cpp (розпізнавання мовлення)" -ForegroundColor Cyan
$bin = Join-Path $root "bin"
$whisper = Join-Path $bin "whisper-cli.exe"

function WhisperRuns {
    if (-not (Test-Path $whisper)) { return $false }
    try {
        $p = Start-Process -FilePath $whisper -ArgumentList "-h" -Wait -PassThru -WindowStyle Hidden
        return ($p.ExitCode -eq 0)
    } catch { return $false }
}
function InstallWhisper($pattern) {
    $rels = Invoke-RestMethod "https://api.github.com/repos/ggml-org/whisper.cpp/releases?per_page=20" -Headers @{ "User-Agent" = "montage-kit" }
    $asset = $null
    foreach ($r in $rels) {
        $asset = $r.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1
        if ($asset) { break }
    }
    if (-not $asset) { return $false }
    $zip = Join-Path $env:TEMP $asset.name
    $tmp = Join-Path $env:TEMP "whisper_unzip"
    Write-Host "   завантажую $($asset.name)"
    curl.exe -L --fail -o $zip $asset.browser_download_url
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip $tmp
    $exe = Get-ChildItem $tmp -Recurse -Filter "whisper-cli.exe" | Select-Object -First 1
    if (-not $exe) { return $false }
    if (Test-Path $bin) { Remove-Item $bin -Recurse -Force }
    New-Item -ItemType Directory -Force $bin | Out-Null
    Copy-Item (Join-Path $exe.DirectoryName "*") $bin -Recurse -Force
    Remove-Item $zip -Force
    Remove-Item $tmp -Recurse -Force
    return (WhisperRuns)
}

if (-not (WhisperRuns)) {
    $gpu = ""
    try { $gpu = (Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join ", " } catch {}
    Write-Host "   відеокарта: $gpu"
    $ok = $false
    if (($gpu -match "NVIDIA") -and (-not $Cpu)) {
        Write-Host "   знайдено NVIDIA: ставлю версію для відеокарти"
        $ok = InstallWhisper "cu(da|blas).*12.*x64\.zip$"
        if (-not $ok) { Write-Host "   версія для NVIDIA не запустилась, ставлю версію для процесора" -ForegroundColor Yellow }
    }
    if (-not $ok) { $ok = InstallWhisper "^whisper-bin-x64\.zip$" }
    if (-not $ok) { throw "Не вдалося поставити whisper.cpp. Завантаж вручну з https://github.com/ggml-org/whisper.cpp/releases і поклади whisper-cli.exe з усіма dll у теку bin\" }
}

Write-Host "5/5 модель large-v3-turbo (1,6 ГБ)" -ForegroundColor Cyan
$models = Join-Path $root "models"
$model = Join-Path $models "ggml-large-v3-turbo.bin"
if (-not (Test-Path $model)) {
    New-Item -ItemType Directory -Force $models | Out-Null
    curl.exe -L --fail -o "$model.part" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin"
    Move-Item "$model.part" $model
}

Write-Host "Перевірка" -ForegroundColor Cyan
Set-Location $root
& $py -m montage doctor

# Встановлення на Windows 10/11.
# Запуск із теки набору:   powershell -ExecutionPolicy Bypass -File install\windows.ps1
# Є відеокарта NVIDIA:      powershell -ExecutionPolicy Bypass -File install\windows.ps1 -Cuda
param([switch]$Cuda)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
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
if (-not (Works python "--version")) { Winget "Python.Python.3.12" }
python -m pip install --upgrade numpy

Write-Host "3/5 Node.js (для графіки HyperFrames)" -ForegroundColor Cyan
if (-not (Works node "--version")) { Winget "OpenJS.NodeJS.LTS" }

Write-Host "4/5 whisper.cpp (розпізнавання мовлення)" -ForegroundColor Cyan
$bin = Join-Path $root "bin"
if (-not (Test-Path (Join-Path $bin "whisper-cli.exe"))) {
    $rels = Invoke-RestMethod "https://api.github.com/repos/ggml-org/whisper.cpp/releases?per_page=20" -Headers @{ "User-Agent" = "montage-kit" }
    $pattern = if ($Cuda) { "cu(da|blas).*12.*x64\.zip$" } else { "^whisper-bin-x64\.zip$" }
    $asset = $null
    foreach ($r in $rels) {
        $asset = $r.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1
        if ($asset) { break }
    }
    if (-not $asset) { throw "Не знайшов збірку whisper.cpp для Windows. Завантаж вручну: https://github.com/ggml-org/whisper.cpp/releases і поклади whisper-cli.exe з усіма dll у теку bin\" }
    $zip = Join-Path $env:TEMP $asset.name
    $tmp = Join-Path $env:TEMP "whisper_unzip"
    Write-Host "   завантажую $($asset.name)"
    curl.exe -L --fail -o $zip $asset.browser_download_url
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip $tmp
    $exe = Get-ChildItem $tmp -Recurse -Filter "whisper-cli.exe" | Select-Object -First 1
    if (-not $exe) { throw "У архіві немає whisper-cli.exe" }
    New-Item -ItemType Directory -Force $bin | Out-Null
    Copy-Item (Join-Path $exe.DirectoryName "*") $bin -Recurse -Force
    Remove-Item $zip, $tmp -Recurse -Force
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
python -m montage doctor

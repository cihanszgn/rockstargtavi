# Zamanlanmış görev "Komixsi Klip Cikar" bunu çalıştırır: her gün 10:00, gün boyu 3 saatte bir klip çıkarma turu (yuvarlak sıra; klip.otomatik_gizli açıksa kapılardan geçenleri gizli yükler).
$ErrorActionPreference = 'Stop'
$kok = Split-Path -Parent $PSScriptRoot
$betik = Join-Path $PSScriptRoot 'klip_otomatik.py'
$py = $null
foreach ($ad in 'py', 'python') {
    $k = Get-Command $ad -ErrorAction SilentlyContinue
    if ($k) { $py = $k.Source; break }
}
if (-not $py) { Write-Error 'Python bulunamadi (py/python).'; exit 2 }
$env:PYTHONUTF8 = '1'
# Gorev durdurulunca Windows yalniz conhost'u kapatir: tur bu sureclerden biri kapaninca kendini kapatir (gorev_bekcisi).
$env:KLIP_TUR_BASLATAN = "$PID"
try {
    $ust = Get-Process -Id (Get-CimInstance Win32_Process -Filter "ProcessId=$PID").ParentProcessId
    if ($ust.ProcessName -eq 'conhost') { $env:KLIP_TUR_BASLATAN = "$PID,$($ust.Id)" }
} catch { }
Set-Location $kok
if ((Split-Path -Leaf $py) -ieq 'py.exe') { & $py -3 $betik } else { & $py $betik }
exit $LASTEXITCODE

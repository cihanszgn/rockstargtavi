# Zamanlanmış görev "Komixi Gunluk Ozet" bunu çalıştırır: her gün 21:00 TR'de 4 kanal özetini Telegram'a yollar.
$ErrorActionPreference = 'Stop'
$kok = Split-Path -Parent $PSScriptRoot
$betik = Join-Path $PSScriptRoot 'gunluk_ozet.py'
$py = $null
foreach ($ad in 'py', 'python') {
    $k = Get-Command $ad -ErrorAction SilentlyContinue
    if ($k) { $py = $k.Source; break }
}
if (-not $py) { Write-Error 'Python bulunamadi (py/python).'; exit 2 }
$env:PYTHONUTF8 = '1'
Set-Location $kok
if ((Split-Path -Leaf $py) -ieq 'py.exe') { & $py -3 $betik --gonder } else { & $py $betik --gonder }
exit $LASTEXITCODE

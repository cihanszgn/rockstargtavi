# Zamanlanmış görev "Komixi Canli Klip" bunu çalıştırır: yarım saatte bir, yalnız o an canlı olan Kick yayıncılarından klip (klip çıktıysa gizli yükleme; herkese açık paylaşım yok). `--kuru` ile yalnız canlı yayıncıları loga yazar.
$ErrorActionPreference = 'Stop'
$kok = Split-Path -Parent $PSScriptRoot
$betik = Join-Path $PSScriptRoot 'klip_canli.py'
$py = $null
foreach ($ad in 'py', 'python') {
    $k = Get-Command $ad -ErrorAction SilentlyContinue
    if ($k) { $py = $k.Source; break }
}
if (-not $py) { Write-Error 'Python bulunamadi (py/python).'; exit 2 }
$env:PYTHONUTF8 = '1'
Set-Location $kok
if ((Split-Path -Leaf $py) -ieq 'py.exe') { & $py -3 $betik @args } else { & $py $betik @args }
exit $LASTEXITCODE

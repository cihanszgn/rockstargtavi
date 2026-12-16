# Komixi panel ajanını (tools/panel_ajan.py) gizli zamanlanmış görev olarak kurar / kaldırır / durumunu gösterir.
# Kullanım:
#   powershell -ExecutionPolicy Bypass -File tools\panel_ajan_kur.ps1            # kur (ya da güncelle) ve başlat
#   powershell -ExecutionPolicy Bypass -File tools\panel_ajan_kur.ps1 -Durum     # görev + süreç + son günlük satırları
#   powershell -ExecutionPolicy Bypass -File tools\panel_ajan_kur.ps1 -Kaldir    # görevi kaldır (dosya silmez)
# Görev: oturum açılınca başlar, pencere açmaz (conhost --headless), ölürse 5 dk nöbet tetiği yeniden başlatır,
# süre sınırı yok, pilde de çalışır, aynı anda tek kopya (ajan ayrıca ajan.kilit ile kendini korur).
# Uyku/uyanma: süreç uykuda donar, uyanınca bağlantı kendiliğinden yeniden kurulur (ajan içinde).
param([switch]$Kaldir, [switch]$Durum)
$ErrorActionPreference = 'Stop'
$Ad = 'Komixi Panel Ajani'
$Kullanici = "$env:USERDOMAIN\$env:USERNAME"
$Kok = Split-Path -Parent $PSScriptRoot
$Betik = Join-Path $PSScriptRoot 'panel_ajan.py'
$Py = (Get-Command py.exe).Source
$Gunluk = Join-Path $HOME '.icerik-paneli\ajan.log'
if ($env:KOMIXI_PANEL_DIZIN) { $Gunluk = Join-Path $env:KOMIXI_PANEL_DIZIN 'ajan.log' }

function Get-AjanSureci {
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='py.exe'" |
        Where-Object { $_.CommandLine -like '*panel_ajan.py*' }
}

if ($Kaldir) {
    Stop-ScheduledTask -TaskName $Ad -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $Ad -Confirm:$false -ErrorAction SilentlyContinue
    Get-AjanSureci | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Output "Kaldırıldı: $Ad"
    exit 0
}

if ($Durum) {
    $t = Get-ScheduledTask -TaskName $Ad -ErrorAction SilentlyContinue
    if (-not $t) { Write-Output "Görev yok: $Ad"; exit 1 }
    $i = Get-ScheduledTaskInfo -TaskName $Ad
    Write-Output ("Görev: {0} | durum {1} | son çalışma {2} | sonuç {3}" -f $Ad, $t.State, $i.LastRunTime, $i.LastTaskResult)
    $s = @(Get-AjanSureci)
    Write-Output ("Süreç: {0}" -f ($(if ($s.Count) { ($s | ForEach-Object { $_.ProcessId }) -join ', ' } else { 'yok' })))
    if (Test-Path $Gunluk) { Get-Content $Gunluk -Tail 5 -Encoding utf8 }
    exit 0
}

if (-not (Test-Path $Betik)) { throw "Betik yok: $Betik" }
$Ayar = Join-Path (Split-Path -Parent $Gunluk) 'ajan.json'
if (-not (Test-Path $Ayar) -and -not $env:KOMIXI_AJAN_ANAHTAR) {
    throw "Ajan ayarı yok. Önce: py -3.12 tools\panel_ajan.py anahtar-uret --sunucu <panel adresi>"
}

$Eylem = New-ScheduledTaskAction -Execute 'conhost.exe' `
    -Argument ("--headless `"{0}`" -3.12 `"{1}`"" -f $Py, $Betik) -WorkingDirectory $Kok
# Oturum açılışı + 5 dakikada bir nöbet: süreç ölmüşse (çökme, elle kapatma) en geç 5 dk içinde yeniden kalkar.
# Çalışıyorsa nöbet tetiği yok sayılır (MultipleInstances IgnoreNew; ajan ayrıca ajan.kilit ile tek kopyadır).
$Nobet = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$Tetik = @((New-ScheduledTaskTrigger -AtLogOn -User $Kullanici), $Nobet)
$Ayarlar = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable -Hidden
$Kisi = New-ScheduledTaskPrincipal -UserId $Kullanici -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $Ad -Action $Eylem -Trigger $Tetik -Settings $Ayarlar -Principal $Kisi `
    -Description 'Komixi içerik paneli için bilgisayar ajanı (giden WebSocket, yalnız izinli işler). tools/panel_ajan_kur.ps1' `
    -Force -ErrorAction Stop | Out-Null
Get-AjanSureci | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-ScheduledTask -TaskName $Ad -ErrorAction Stop
Write-Output "Kuruldu ve başlatıldı: $Ad"

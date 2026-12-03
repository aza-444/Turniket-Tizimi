$PythonPath = "$PSScriptRoot\venv\Scripts\python.exe"
$ScriptPath = "$PSScriptRoot\main.py"
$WorkDir = "$PSScriptRoot"

$TaskName = "HikvisionTelegramBot"

Write-Host "Botni fonda ishga tushirish xizmati o'rnatilmoqda..."

# Har doim ishga tushishi uchun action
$Action = New-ScheduledTaskAction -Execute $PythonPath -Argument $ScriptPath -WorkingDirectory $WorkDir

# Windows yonganda avto-start
$Trigger = New-ScheduledTaskTrigger -AtStartup

# SYSTEM huquqida va yashirincha qotib qolmasligi uchun
$Principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -Hidden -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries -ExecutionTimeLimit 0

# Eskisini tozalash
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Force

Write-Host "Bajarildi! 'HikvisionTelegramBot' vazifasi yaratildi." -ForegroundColor Green
Write-Host "Bot endi doimiy fonda, administrator (SYSTEM) sifatida ishlaydi."
Write-Host ""
Write-Host "Hozir botni darhol fonda ishga tushirish uchun quyidagi tugmani bosing..."
Start-ScheduledTask -TaskName $TaskName
Write-Host "Bot muvaffaqiyatli ishga tushirildi! Derazani yopishingiz mumkin." -ForegroundColor Cyan
Pause

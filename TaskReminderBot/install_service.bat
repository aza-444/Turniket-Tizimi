@echo off
:: Admin huquqlarini tekshirish
net session >nul 2>&1
if %errorLevel% == 0 (
    echo Administrator rights confirmed!
) else (
    echo Requesting Administrator rights...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

echo Installing TaskReminderBot as a background service...
schtasks /create /tn "TaskReminderBot" /tr "wscript.exe \"C:\Users\AZA\Desktop\Terminal\TaskReminderBot\run_bot.vbs\"" /sc onstart /ru SYSTEM /rl HIGHEST /f

echo.
echo ========================================================
echo SUCCESS: Bot was registered to start automatically!
echo Even if you don't log in, it will run on system boot.
echo ========================================================
pause

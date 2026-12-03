@echo off
title Hikvision Terminal Bot
cd /d "C:\Users\AZA\Desktop\Terminal"

:restart
echo [%date% %time%] Bot ishga tushmoqda...
"C:\Users\AZA\Desktop\Terminal\venv\Scripts\python.exe" "C:\Users\AZA\Desktop\Terminal\main.py"
echo [%date% %time%] Bot to'xtadi. 5 soniyadan so'ng qayta ishga tushadi...
ping 127.0.0.1 -n 6 >nul
goto restart

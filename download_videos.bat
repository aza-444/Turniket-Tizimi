@echo off
chcp 65001 > nul
title Hikvision NVR Video Downloader
cd /d "%~dp0"

echo ===================================================
echo     HIKVISION NVR (DS-7608NI-K2) VIDEO YUKLASH
echo ===================================================
echo.

".\venv\Scripts\python.exe" "hikvision_downloader.py" %*

echo.
pause

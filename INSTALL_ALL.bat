@echo off
chcp 65001 >nul
title Turniket Tizimi - Avtomatik O'rnatish
echo ============================================================
echo   TURNIKET TIZIMI - HAMMA NARSANI AVTOMATIK O'RNATISH
echo   (Python + Paketlar + .exe + Windows Avto-Start)
echo ============================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_auto.ps1"

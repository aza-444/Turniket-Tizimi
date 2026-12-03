@echo off
chcp 65001 >nul
title Turniket Tizimi — Django Server
echo ========================================================
echo   Turniket va Xodimlarni Boshqarish Tizimi (IVMS-4200)
echo ========================================================
echo.
echo Server ishga tushirilmoqda...
echo Brauzerda oching: http://127.0.0.1:8008/
echo.
python manage.py runserver 0.0.0.0:8008
pause

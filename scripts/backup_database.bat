@echo off
setlocal EnableExtensions
chcp 65001 >nul
set "INSTALL_DIR=C:\MedicalBooking"
if not "%MEDICAL_BOOKING_HOME%"=="" set "INSTALL_DIR=%MEDICAL_BOOKING_HOME%"
set "MEDICAL_BOOKING_CONFIG=%INSTALL_DIR%\config\config.ini"
cd /d "%INSTALL_DIR%"
"%INSTALL_DIR%\runtime\Scripts\python.exe" -m flask --app run.py backup
exit /b %ERRORLEVEL%


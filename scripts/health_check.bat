@echo off
setlocal EnableExtensions
chcp 65001 >nul
set "INSTALL_DIR=C:\MedicalBooking"
if not "%MEDICAL_BOOKING_HOME%"=="" set "INSTALL_DIR=%MEDICAL_BOOKING_HOME%"
"%INSTALL_DIR%\runtime\Scripts\python.exe" "%INSTALL_DIR%\scripts\health_check.py"
exit /b %ERRORLEVEL%


@echo off
setlocal EnableExtensions
chcp 65001 >nul
set "INSTALL_DIR=C:\MedicalBooking"
if not "%MEDICAL_BOOKING_HOME%"=="" set "INSTALL_DIR=%MEDICAL_BOOKING_HOME%"
net session >nul 2>&1
if errorlevel 1 (
  echo 错误：请右键选择“以管理员身份运行”。
  exit /b 1
)
if "%~1"=="" (
  echo 用法：restore_database.bat 完整备份文件路径
  exit /b 2
)
set "MEDICAL_BOOKING_CONFIG=%INSTALL_DIR%\config\config.ini"
cd /d "%INSTALL_DIR%"
echo 警告：执行恢复前必须在任务计划程序中停止 MedicalBookingServer 任务。
"%INSTALL_DIR%\runtime\Scripts\python.exe" -m flask --app run.py restore "%~f1"
exit /b %ERRORLEVEL%

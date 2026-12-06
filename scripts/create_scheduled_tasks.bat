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

schtasks /Create /TN "MedicalBookingServer" /TR "%INSTALL_DIR%\scripts\start_server.bat" /SC ONSTART /RU SYSTEM /RL HIGHEST /F
if errorlevel 1 (
  echo 创建开机启动任务失败。
  exit /b 1
)
schtasks /Create /TN "MedicalBookingDailyBackup" /TR "%INSTALL_DIR%\scripts\backup_database.bat" /SC DAILY /ST 02:00 /RU SYSTEM /RL HIGHEST /F
if errorlevel 1 (
  echo 创建每日备份任务失败。
  exit /b 1
)
echo 已创建 MedicalBookingServer 和 MedicalBookingDailyBackup。
echo 请在任务计划程序中将失败重启设置为：每 1 分钟重试，最多 3 次。
exit /b 0

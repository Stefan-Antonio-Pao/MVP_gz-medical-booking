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
  echo 用法：
  echo   create_admin.bat 管理员用户名
  echo   create_admin.bat create 管理员用户名
  echo   create_admin.bat reset 管理员用户名
  echo   create_admin.bat disable 管理员用户名
  echo   create_admin.bat enable 管理员用户名
  exit /b 2
)
set "MEDICAL_BOOKING_CONFIG=%INSTALL_DIR%\config\config.ini"
cd /d "%INSTALL_DIR%"
if "%~2"=="" (
  set "ACTION=create"
  set "USERNAME=%~1"
) else (
  set "ACTION=%~1"
  set "USERNAME=%~2"
)
if /I "%ACTION%"=="create" (
  "%INSTALL_DIR%\runtime\Scripts\python.exe" -m flask --app run.py create-admin "%USERNAME%"
  exit /b %ERRORLEVEL%
)
if /I "%ACTION%"=="reset" (
  "%INSTALL_DIR%\runtime\Scripts\python.exe" -m flask --app run.py reset-admin-password "%USERNAME%"
  exit /b %ERRORLEVEL%
)
if /I "%ACTION%"=="disable" (
  "%INSTALL_DIR%\runtime\Scripts\python.exe" -m flask --app run.py set-admin-active "%USERNAME%" no
  exit /b %ERRORLEVEL%
)
if /I "%ACTION%"=="enable" (
  "%INSTALL_DIR%\runtime\Scripts\python.exe" -m flask --app run.py set-admin-active "%USERNAME%" yes
  exit /b %ERRORLEVEL%
)
echo 错误：未知操作 %ACTION%。
exit /b 2

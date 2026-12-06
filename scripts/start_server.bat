@echo off
setlocal EnableExtensions
chcp 65001 >nul
set "INSTALL_DIR=C:\MedicalBooking"
if not "%MEDICAL_BOOKING_HOME%"=="" set "INSTALL_DIR=%MEDICAL_BOOKING_HOME%"
set "MEDICAL_BOOKING_CONFIG=%INSTALL_DIR%\config\config.ini"

if not exist "%INSTALL_DIR%\runtime\Scripts\waitress-serve.exe" (
  echo 错误：Waitress 未安装，请先运行 install.bat。
  exit /b 1
)
cd /d "%INSTALL_DIR%"
echo [%date% %time%] 启动体检登记服务>>"%INSTALL_DIR%\logs\startup.log"
"%INSTALL_DIR%\runtime\Scripts\waitress-serve.exe" --host=0.0.0.0 --port=8080 --threads=4 --call app:create_app >>"%INSTALL_DIR%\logs\startup.log" 2>&1
set "RESULT=%ERRORLEVEL%"
echo [%date% %time%] 服务退出，代码 %RESULT%>>"%INSTALL_DIR%\logs\startup.log"
exit /b %RESULT%


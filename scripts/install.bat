@echo off
setlocal EnableExtensions
chcp 65001 >nul

set "INSTALL_DIR=C:\MedicalBooking"
if not "%MEDICAL_BOOKING_HOME%"=="" set "INSTALL_DIR=%MEDICAL_BOOKING_HOME%"
if "%PYTHON_EXE%"=="" set "PYTHON_EXE=python"

net session >nul 2>&1
if errorlevel 1 (
  echo 错误：请右键选择“以管理员身份运行”。
  exit /b 1
)

if not exist "%PYTHON_EXE%" (
  "%PYTHON_EXE%" --version >nul 2>&1
  if errorlevel 1 (
    echo 错误：找不到 Python。请设置 PYTHON_EXE 为 Python 3.8.10 x64 的完整路径。
    exit /b 1
  )
)

"%PYTHON_EXE%" -c "import platform,sys; sys.exit(0 if sys.version_info[:3] == (3,8,10) and platform.architecture()[0] == '64bit' else 1)"
if errorlevel 1 (
  echo 错误：生产环境必须使用 Python 3.8.10 x64。
  exit /b 1
)

if not exist "%INSTALL_DIR%\app\__init__.py" (
  echo 错误：请先将完整 application 内容复制到 %INSTALL_DIR%。
  exit /b 1
)
if not exist "%INSTALL_DIR%\wheels" (
  echo 错误：缺少离线依赖目录 %INSTALL_DIR%\wheels。
  exit /b 1
)

for %%D in (data exports backups logs config) do if not exist "%INSTALL_DIR%\%%D" mkdir "%INSTALL_DIR%\%%D"
if errorlevel 1 exit /b 1

if not exist "%INSTALL_DIR%\runtime\Scripts\python.exe" (
  "%PYTHON_EXE%" -m venv "%INSTALL_DIR%\runtime"
  if errorlevel 1 exit /b 1
)

"%INSTALL_DIR%\runtime\Scripts\python.exe" -m pip install --no-index --find-links="%INSTALL_DIR%\wheels" -r "%INSTALL_DIR%\requirements-lock.txt"
if errorlevel 1 (
  echo 错误：离线依赖安装失败，请检查 wheels 是否完整。
  exit /b 1
)

"%INSTALL_DIR%\runtime\Scripts\python.exe" "%INSTALL_DIR%\scripts\generate_config.py" "%INSTALL_DIR%\config\config.example.ini" "%INSTALL_DIR%\config\config.ini"
if errorlevel 1 exit /b 1

set "MEDICAL_BOOKING_CONFIG=%INSTALL_DIR%\config\config.ini"
cd /d "%INSTALL_DIR%"
"%INSTALL_DIR%\runtime\Scripts\python.exe" -m flask --app run.py init-db
if errorlevel 1 (
  echo 错误：数据库初始化失败，请查看屏幕信息和日志。
  exit /b 1
)

echo.
echo 安装完成。下一步请运行：scripts\create_admin.bat 管理员用户名
echo 创建管理员后运行 scripts\start_server.bat，并执行 scripts\health_check.bat。
exit /b 0


@echo off
setlocal EnableExtensions
chcp 65001 >nul
net session >nul 2>&1
if errorlevel 1 (
  echo 错误：请右键选择“以管理员身份运行”。
  exit /b 1
)
netsh advfirewall firewall delete rule name="MedicalBooking TCP 8080" >nul 2>&1
netsh advfirewall firewall add rule name="MedicalBooking TCP 8080" dir=in action=allow protocol=TCP localport=8080 remoteip=192.168.100.0/24 profile=any
if errorlevel 1 (
  echo 防火墙规则配置失败。
  exit /b 1
)
echo 防火墙规则已配置：仅允许 192.168.100.0/24 访问 TCP 8080。
exit /b 0


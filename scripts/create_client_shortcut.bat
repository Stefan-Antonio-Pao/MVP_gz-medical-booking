@echo off
setlocal EnableExtensions
chcp 65001 >nul
set "TARGET=%USERPROFILE%\Desktop\体检时间登记系统.url"
>"%TARGET%" echo [InternetShortcut]
>>"%TARGET%" echo URL=http://192.168.100.101:8080
>>"%TARGET%" echo IconIndex=0
echo 已创建桌面快捷方式：%TARGET%
exit /b 0

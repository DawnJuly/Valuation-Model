@echo off
setlocal
pushd "%~dp0"
powershell.exe -NoProfile -File ".\start.ps1" -IfNeeded
if errorlevel 1 pause
popd
endlocal

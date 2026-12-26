@echo off
setlocal
pushd "%~dp0"
if exist "target\valuation.jar" (
    powershell.exe -NoProfile -File ".\start.ps1" -SkipBuild
) else (
    powershell.exe -NoProfile -File ".\start.ps1"
)
if errorlevel 1 pause
popd
endlocal

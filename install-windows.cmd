@echo off
setlocal
cd /d "%~dp0"

net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Requesting Administrator permission...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs -WorkingDirectory '%~dp0'"
  exit /b 0
)

echo Installing Husb Accounting production runtime...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\install-local.ps1" -InstallDir "%~dp0"
if errorlevel 1 (
  echo.
  echo Installation failed. Review the message above.
  pause
  exit /b 1
)

echo.
echo Installation completed successfully.
echo Open: http://127.0.0.1:5173/login
pause
endlocal

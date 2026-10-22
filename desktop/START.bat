@echo off
setlocal
cd /d "%~dp0"
where node >nul 2>&1
if errorlevel 1 (
  echo Node.js is required. Install the LTS build from https://nodejs.org and double-click START.bat again.
  pause
  exit /b 1
)
call npm install
if errorlevel 1 (
  echo npm install failed. Desktop computer use needs the nut.js package to install.
  pause
  exit /b 1
)
call npm start
if errorlevel 1 (
  echo Daedalus exited with an error.
  pause
  exit /b 1
)
endlocal

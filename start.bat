@echo off
REM Memetic - the dashboard and the runner, together.
REM Two processes on purpose: the dashboard must never be the reason the
REM engine stops trading.
cd /d "%~dp0"

REM Refuse to start a second copy. Every extra process shares this machine's
REM IP with the others, and GMGN bans the IP rather than the process - a
REM duplicate runner does not double the work, it doubles the bans and then
REM extends them for everybody.
netstat -ano | findstr /R /C:"127.0.0.1:8700 .*LISTENING" >nul
if not errorlevel 1 (
  echo Memetic is already running on http://127.0.0.1:8700
  echo Opening the dashboard instead of starting a second copy.
  start http://127.0.0.1:8700
  ping -n 4 127.0.0.1 >nul 2>&1
  exit /b 0
)

start "Memetic dashboard" cmd /k python -m metic.web
start "Memetic runner" cmd /k python -m metic.runner --loop
ping -n 4 127.0.0.1 >nul 2>&1
start http://127.0.0.1:8700

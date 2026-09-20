@echo off
REM Memetic - the dashboard and the hunt, together.
REM Two processes on purpose: the dashboard must never be the reason the
REM engine stops trading.
cd /d "%~dp0"
start "Memetic dashboard" cmd /k python -m metic.web
start "Memetic runner" cmd /k python -m metic.runner --loop
timeout /t 2 >nul
start http://127.0.0.1:8700

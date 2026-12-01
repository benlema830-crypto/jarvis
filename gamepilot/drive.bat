@echo off
rem Jarvis takes the wheel in GTA VI. Double-click, or run from anywhere; extra options go on the end
rem (for example: drive.bat --max-gas 0.6 --play-seconds 300).
rem Then: in the car, on a road, waypoint set. F8 hands the wheel over and takes it back, F9 ends.
rem Touching your own controller makes it let go for three seconds.
cd /d "%~dp0.."
gamepilot\.venv\Scripts\python.exe -c "import socket,sys; s=socket.socket(); s.settimeout(0.3); sys.exit(0 if s.connect_ex(('127.0.0.1',7791))==0 else 1)"
if errorlevel 1 (
    echo Connecting Jarvis's controller...
    start "Jarvis controller" /min gamepilot\.venv\Scripts\python.exe -m gamepilot.padserver
    timeout /t 3 /nobreak >nul
)
echo Waiting for F8. F9 ends.
gamepilot\.venv\Scripts\python.exe -m gamepilot.pilot --start-paused --no-coach --max-gas 0.45 --play-seconds 150 %*
pause

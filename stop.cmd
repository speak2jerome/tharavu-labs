@echo off
rem Stop Tharavu Labs and keep it stopped: the model leaves the GPU, the Studio stops answering (also on the phone).
rem It stays stopped, also after signing in again, until you run start.cmd.
rem To free the GPU for a while without stopping the Studio, use "Stop runtime" at the bottom of the Studio instead.
setlocal
cd /d "%~dp0"
if not exist "state" mkdir "state"
echo stopped with stop.cmd on %date% %time%> "state\keeper.off"
echo Stopping Tharavu Labs...
set /a tries=0
:wait
curl -s -o nul --max-time 2 http://127.0.0.1:8790/api/status
if errorlevel 1 goto stopped
set /a tries+=1
if %tries% geq 20 goto still
ping -n 3 127.0.0.1 >nul
goto wait
:stopped
echo Stopped. Start it again with start.cmd.
exit /b 0
:still
echo It still answers. If it was started in a window with start.cmd, press Ctrl+C in that window.
exit /b 1

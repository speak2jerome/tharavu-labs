@echo off
rem Start Tharavu Labs and open it in the browser.
rem   With the background task installed (scripts\autostart.py, see README "Keeping it running"): starts that
rem   task, which keeps the Studio running without a window. Stop it with stop.cmd.
rem   Without it: makes sure Docker is up and the UI is built, then runs the server in this window (Ctrl+C stops it).
setlocal
cd /d "%~dp0"
if not defined LLMDYNO_DATA set "LLMDYNO_DATA=C:\LocalDA\llmdyno"
set "PYTHONIOENCODING=utf-8"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

if not exist ".venv\Scripts\python.exe" (
  echo The Python environment is missing: .venv\Scripts\python.exe
  echo See README.md, "Rebuilding the environment".
  exit /b 1
)

rem stop.cmd leaves this file to keep the Studio stopped; starting it takes the file away
rem (waits below use ping, not timeout: timeout refuses to run where there is no console to read a key from)
if exist "state\keeper.off" del "state\keeper.off"

curl -s -o nul --max-time 3 http://127.0.0.1:8790/api/status
if errorlevel 1 goto not_running
echo Tharavu Labs is already running.
start "" http://127.0.0.1:8790
exit /b 0
:not_running

schtasks /query /tn "Tharavu Labs" >nul 2>&1
if errorlevel 1 goto foreground
echo Starting Tharavu Labs in the background. The task "Tharavu Labs" keeps it running; stop it with stop.cmd.
schtasks /run /tn "Tharavu Labs" >nul
set /a tries=0
:bg_wait
curl -s -o nul --max-time 3 http://127.0.0.1:8790/api/status
if not errorlevel 1 goto bg_ok
set /a tries+=1
if %tries% geq 90 (
  echo It did not answer within three minutes. See state\logs\keeper.log and state\logs\server.log
  exit /b 1
)
ping -n 3 127.0.0.1 >nul
goto bg_wait
:bg_ok
start "" http://127.0.0.1:8790
echo Running.
exit /b 0

:foreground
docker version --format "{{.Server.Version}}" >nul 2>&1
if not errorlevel 1 goto docker_ok
echo Docker is not running. Starting Docker Desktop, this takes about a minute...
llmdyno start-docker >nul 2>&1
set /a tries=0
:docker_wait
docker version --format "{{.Server.Version}}" >nul 2>&1
if not errorlevel 1 goto docker_ok
set /a tries+=1
if %tries% geq 50 (
  echo Docker did not come up. Start Docker Desktop yourself, or run:  llmdyno repair-docker
  exit /b 1
)
ping -n 4 127.0.0.1 >nul
goto docker_wait
:docker_ok

if exist "ui\dist\index.html" goto ui_ok
echo Building the Studio UI, once...
if not exist "ui\node_modules" call npm --prefix ui install
call npm --prefix ui run build
if errorlevel 1 (
  echo The UI build failed. See the messages above.
  exit /b 1
)
:ui_ok

".venv\Scripts\python.exe" run.py --open %*

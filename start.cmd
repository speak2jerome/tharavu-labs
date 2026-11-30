@echo off
rem Start Tharavu Labs: makes sure Docker is up and the UI is built, then starts the server and opens the browser.
rem Extra arguments are passed on (none are needed). Stop with Ctrl+C in this window.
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
timeout /t 3 /nobreak >nul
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

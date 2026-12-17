@echo off
rem Archives Accession Workbench, desktop version (Windows).
rem First run creates a private Python environment in this folder; later runs start in seconds.
setlocal
cd /d "%~dp0.."
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist ".venv-desktop\Scripts\python.exe" (
  echo Setting up for the first time. This takes a few minutes...
  %PY% -m venv .venv-desktop || (echo Python 3.10 or newer is needed: https://www.python.org/downloads/ & pause & exit /b 1)
  ".venv-desktop\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv-desktop\Scripts\python.exe" -m pip install --quiet -r desktop\requirements-desktop.txt || (echo Install failed. & pause & exit /b 1)
)
if exist "desktop\lumen.key" set /p LUMEN_API_KEY=<"desktop\lumen.key"
if not defined LUMEN_API_KEY echo No Lumen key found in desktop\lumen.key. The "offline" setting still works.
set RUNS=%USERPROFILE%\ArchivesWorkbench\runs
if not exist "%RUNS%" mkdir "%RUNS%"
start "" http://127.0.0.1:8911/app/
echo The app is at http://127.0.0.1:8911/app/  (close this window to stop it)
".venv-desktop\Scripts\python.exe" scripts\review_server.py --runs "%RUNS%" --live --local-folders --allow-remote --port 8911
pause

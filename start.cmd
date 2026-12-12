@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if defined SHILU_PYTHON goto selected
if exist ".venv\Scripts\python.exe" (
  set "SHILU_PYTHON=.venv\Scripts\python.exe"
  goto selected
)
python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
  set "SHILU_PYTHON=python"
  goto selected
)
py -3 -B run.py %*
goto finished
:selected
"%SHILU_PYTHON%" -B run.py %*
:finished
if errorlevel 1 (
  echo Please check Python 3.10+ and the data directory. See README.md.
  pause
  exit /b 1
)
endlocal

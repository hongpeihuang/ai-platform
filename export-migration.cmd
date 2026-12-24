@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
rem Export a self-contained migration package (zip); requires Python 3.15+
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3.15 --version >nul 2>nul
if errorlevel 1 goto use_python
py -3.15 scripts\migrate.py export %*
set "RC=%ERRORLEVEL%"
goto finish
:use_python
where python >nul 2>nul
if errorlevel 1 goto no_python
python scripts\migrate.py export %*
set "RC=%ERRORLEVEL%"
goto finish
:no_python
echo Python 3.15+ was not found. Install Python 3.15.3 and enable "Add Python to PATH".
pause
exit /b 1
:finish
if not "%RC%"=="0" (
  echo.
  echo Export failed. See the messages above.
  pause
)
exit /b %RC%

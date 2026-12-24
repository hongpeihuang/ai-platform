@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
rem One-click launcher: prefers Python 3.15, then runs scripts\deploy.py start
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3.15 --version >nul 2>nul
if errorlevel 1 goto use_python
py -3.15 scripts\deploy.py start %*
set "RC=%ERRORLEVEL%"
goto finish
:use_python
where python >nul 2>nul
if errorlevel 1 goto no_python
python scripts\deploy.py start %*
set "RC=%ERRORLEVEL%"
goto finish
:no_python
echo Python 3.15+ was not found. Install Python 3.15.3 and enable "Add Python to PATH".
pause
exit /b 1
:finish
if not "%RC%"=="0" (
  echo.
  echo Startup failed. See the messages above and the manuals in the docs folder.
  pause
)
exit /b %RC%

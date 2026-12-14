@echo off
rem DogBuddyCn — 本地桌面 Harness 启动器（启动本地服务 + 独立窗口）
rem 数据与配置默认在 %LOCALAPPDATA%\dogbuddy；可传 --no-browser / --browser edge|chrome
setlocal
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not exist ".venv\Scripts\python.exe" if exist "%LOCALAPPDATA%\dogbuddy\venv\Scripts\python.exe" set "PY=%LOCALAPPDATA%\dogbuddy\venv\Scripts\python.exe"
"%PY%" manage.py desktop %*
if errorlevel 1 pause

@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist logs mkdir logs

rem 优先用本机真实安装的 Python 3.13，找不到就退回 PATH 里的 python
set "PY=C:\Users\84794\AppData\Local\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

"%PY%" scripts\run_daily.py >> logs\scheduler.log 2>&1
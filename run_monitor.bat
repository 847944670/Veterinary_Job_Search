@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist logs mkdir logs

rem 优先用本机真实安装的 Python 3.13，找不到就退回 PATH 里的 python
set "PY=C:\Users\84794\AppData\Local\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

rem 常驻实时监控：每 120 秒检查高校人才网 8 个栏目，有新公告就重建网站并弹提醒
rem --deploy：抓到新岗位时同时重新部署线上站点（约 30-60 秒）
rem 同时启动本地推送服务 http://127.0.0.1:8765/ ，用浏览器打开该地址可收到实时横幅
"%PY%" scripts\watch_live.py --interval 120 --deploy --open
if errorlevel 1 pause

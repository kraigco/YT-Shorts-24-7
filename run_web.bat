@echo off
cd /d %~dp0
.venv\Scripts\python web.py
if errorlevel 1 pause

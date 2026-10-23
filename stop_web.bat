@echo off
rem Stops the dashboard and anything it is running (a render stops too; it resumes on the next start).
powershell -NoProfile -Command "$port = 8765; $m = Select-String -Path '%~dp0.env' -Pattern '^\s*DASHBOARD_PORT\s*=\s*(\d+)' -ErrorAction SilentlyContinue; if ($m) { $port = $m.Matches[0].Groups[1].Value }; $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; if ($c) { taskkill /T /F /PID $c.OwningProcess | Out-Null; 'Dashboard stopped.' } else { 'Dashboard is not running.' }"
timeout /t 3 >nul

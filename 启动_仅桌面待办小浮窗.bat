@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -WindowStyle Hidden -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'wechat-agent-bridge.*(run\.py|launch_desktop\.pyw|desktop_todo_app)' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0run.py" --app hybrid --mode widget
) else (
    start "" python "%~dp0run.py" --app hybrid --mode widget
)

@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PY_EXE=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY_EXE=%~dp0.venv\Scripts\python.exe"
echo 正在启动微信 + QQ + 企业微信三端实时待办手机在线同步服务（仅同步待办，物理隔离原始聊天库）...
"%PY_EXE%" -m bridge.start_mobile_tunnel
pause

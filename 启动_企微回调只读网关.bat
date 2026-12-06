@echo off
chcp 65001 >nul
title 企业微信 (WeCom) 本地只读回调与 Webhook 网关
cd /d "%~dp0"
echo ================================================================
echo   企业微信 (WeCom) 本地只读回调与 JSON Webhook 接收网关 (v3.1)
echo   默认监听: http://127.0.0.1:18796 (支持 wecom_config.json 与 --wecom-port 覆盖)
echo   官方回调: GET/POST /wecom/callback
echo   JSON接口: POST     /wecom/webhook
echo   健康检查: GET      /health
echo   安全原则: 严格被动只读接收，绝不自动代发消息
echo ================================================================
echo.
set "PY_CMD="
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PY_CMD=%~dp0.venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else (
        set "PY_CMD=py -3"
    )
)
if /I "%PY_CMD%"=="py -3" (
    py -3 "%~dp0run.py" --wecom-callback %*
) else (
    "%PY_CMD%" "%~dp0run.py" --wecom-callback %*
)
echo.
if %errorlevel% neq 0 (
    echo [错误] 企微回调网关异常退出，请检查 Python 环境或端口占用。
)
pause

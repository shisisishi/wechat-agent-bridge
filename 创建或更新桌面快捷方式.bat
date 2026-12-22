@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==============================================================
echo   WeChat + QQ + WeCom Agent Bridge - 创建/更新桌面快捷方式
echo ==============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.10+ 并勾选 Add Python to PATH。
    pause
    exit /b 1
)

python "%~dp0run.py" --install-shortcuts
if errorlevel 1 (
    echo.
    echo [失败] 桌面快捷方式创建或更新未成功，请查看上方提示。
    pause
    exit /b 1
)

echo.
echo 已完成！现在可直接双击桌面上的「微信实时待办」或「微信待办小浮窗」无黑框启动。
pause

@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   微信 + QQ 待办助手 (WeChat Agent Bridge) 检查更新工具
echo ============================================================
echo.
python "%~dp0run.py" --check-update
echo.
set /p DO_UPD=是否立即执行安全一键更新（自动保护 .env / 数据库 / 个人配置）？[Y/N]: 
if /i not "%DO_UPD%"=="Y" (
    echo 已取消更新。
    pause
    exit /b 0
)
echo.
echo 正在拉取并应用更新...
python "%~dp0run.py" --update
if not errorlevel 1 (
    echo.
    echo 正在同步桌面快捷方式...
    python "%~dp0run.py" --install-shortcuts
)
echo.
set /p DO_PIP=如需同步 Python 依赖（pip install -r requirements.txt），请输入 Y 回车（直接回车跳过）: 
if /i "%DO_PIP%"=="Y" (
    python -m pip install -r "%~dp0requirements.txt"
)
echo.
pause

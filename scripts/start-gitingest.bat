@echo off
chcp 65001 >nul
cd /d "%~dp0.."

set LOG_LEVEL=INFO
rem Upload limits: also configurable in .env (ZIP_MAX_FILES, ZIP_MAX_UNCOMPRESSED_MB)

echo.
echo  Gitingest 开发服务器
echo  地址: http://127.0.0.1:8000
echo  按 Ctrl+C 停止
echo.

start "" "http://127.0.0.1:8000"

python -m uvicorn server.main:app --reload --app-dir src
if errorlevel 1 (
    echo.
    echo 启动失败。请确认已安装依赖: pip install -e ".[server,dev]"
    pause
)

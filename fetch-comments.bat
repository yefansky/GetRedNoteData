@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

if not exist ".venv\Scripts\activate.bat" (
  echo 虚拟环境不存在，请先运行 get-xhs-cookie.bat 安装依赖。
  pause
  exit /b 1
)

call ".venv\Scripts\activate.bat"

echo ========================================
echo   小红书评论抓取工具
echo ========================================
echo.
echo Cookie 文件: xhs_cookie.txt
if exist "xhs_cookie.txt" (
  echo [已找到]
) else (
  echo [未找到] 请先运行 get-xhs-cookie.bat 扫码登录获取 Cookie
  pause
  exit /b 1
)
echo.

set "XHS_URL="
set /p XHS_URL=请输入小红书笔记URL:

if "%XHS_URL%"=="" (
  echo 未输入URL，退出。
  pause
  exit /b 1
)

echo.
echo 正在抓取: %XHS_URL%
echo.

python fetch_xhs_comments.py --url "%XHS_URL%"

echo.
pause

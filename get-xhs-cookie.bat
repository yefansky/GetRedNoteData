@echo off
chcp 936 >nul
setlocal

cd /d "%~dp0"

echo [1/4] 检查 Python...
python --version >nul 2>&1
if errorlevel 1 (
  echo 未检测到 python，请先安装 Python 3.10+ 并加入 PATH。
  pause
  exit /b 1
)

if not exist ".venv" (
  echo [2/4] 创建虚拟环境 .venv ...
  python -m venv .venv
  if errorlevel 1 (
    echo 虚拟环境创建失败。
    pause
    exit /b 1
  )
)

call ".venv\Scripts\activate.bat"

echo [3/4] 安装依赖...
python -m pip install -U pip >nul 2>&1
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo 依赖安装失败。
  pause
  exit /b 1
)

echo [4/4] 启动浏览器获取 Cookie...
echo.
echo 即将弹出浏览器窗口，请在窗口中扫码登录小红书。
echo 登录成功后 Cookie 会自动保存，窗口会自动关闭。
echo.
python xhs_cookie_server.py --local

echo.
pause

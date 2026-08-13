@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo   WinOCR 3.0 安装
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 python，请先安装 Python 3.10 - 3.14
    echo        下载: https://www.python.org/downloads/
    echo        安装时务必勾选 "Add Python to PATH"
    pause
    exit /b 1
)

for /f "tokens=2" %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo [1/4] Python %PYVER%

if not exist ".venv\Scripts\python.exe" (
    echo [2/4] 创建虚拟环境 .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [错误] 虚拟环境创建失败
        pause
        exit /b 1
    )
) else (
    echo [2/4] 虚拟环境已存在，跳过
)

set PY=.venv\Scripts\python.exe
for /f "tokens=2" %%v in ('%PY% -V') do set VENVVER=%%v
echo       虚拟环境 Python : %VENVVER%   （与上面的系统版本不同属正常）


echo [3/4] 安装依赖（首次约 200MB，请耐心等待）...
%PY% -m pip install --upgrade pip -q
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [警告] 部分依赖安装失败。可先跑自检看缺哪一项：
    echo        .venv\Scripts\python.exe main.py doctor
    pause
)

echo [4/4] 自检...
%PY% main.py doctor

echo.
echo ============================================================
echo   安装完成
echo ------------------------------------------------------------
echo   启动图形界面 : 双击 run.bat
echo   自检         : .venv\Scripts\python.exe main.py doctor
echo   命令行识别   : .venv\Scripts\python.exe main.py ocr 图片.png -t zh-CN
echo ============================================================
pause

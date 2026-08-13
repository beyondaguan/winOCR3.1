@echo off
chcp 936 >nul
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" main.py
    goto :eof
)

if exist ".venv\Scripts\python.exe" (
    start "" ".venv\Scripts\python.exe" main.py
    goto :eof
)

echo.
echo [错误] 未找到虚拟环境 .venv
echo        请先双击运行 setup.bat 完成安装。
echo.
pause

@echo off
setlocal
cd /d "%~dp0"
title 映窗投屏

if not exist "%~dp0run.py" (
    echo.
    echo   [x] 当前目录缺少 run.py，请把整个文件夹解压完整后再运行。
    echo.
    pause
    exit /b 1
)

rem ============ 1. 找 Python ============
set "PYRUN="
set "PYW="

rem 优先用项目自带的虚拟环境（依赖已装好，双击即用）
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYRUN="%~dp0.venv\Scripts\python.exe""
    if exist "%~dp0.venv\Scripts\pythonw.exe" set "PYW="%~dp0.venv\Scripts\pythonw.exe""
    goto got_python
)

rem 其次 PATH 里的 python。注意：Windows 自带的应用商店别名会假装成 python，所以要实际跑一次
python -V >nul 2>nul
if not errorlevel 1 (
    set "PYRUN=python"
    where pythonw >nul 2>nul
    if not errorlevel 1 set "PYW=pythonw"
    goto got_python
)

rem 再试 py 启动器（有些机器上 py -3 指向已卸载的旧版本，同样要实测）
py -3 -V >nul 2>nul
if not errorlevel 1 (
    set "PYRUN=py -3"
    where pyw >nul 2>nul
    if not errorlevel 1 set "PYW=pyw -3"
    goto got_python
)

rem 最后在常见安装目录里找
for /d %%v in ("%LOCALAPPDATA%\Programs\Python\Python3*" "C:\Program Files\Python3*" "C:\Python3*") do (
    if not defined PYRUN if exist "%%~v\python.exe" (
        set "PYRUN="%%~v\python.exe""
        if exist "%%~v\pythonw.exe" set "PYW="%%~v\pythonw.exe""
    )
)

if not defined PYRUN (
    echo.
    echo   [x] 这台电脑没有找到可用的 Python。
    echo.
    echo       1^) 打开 https://www.python.org/downloads/ 下载 Python 3.10 或更新版本
    echo       2^) 安装第一步务必勾选  Add python.exe to PATH
    echo       3^) 装好后重新双击本文件
    echo.
    pause
    exit /b 1
)

:got_python

rem ============ 2. 版本与依赖 ============
%PYRUN% -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo.
    echo   [x] Python 版本过低，需要 3.10 及以上。当前版本：
    %PYRUN% -V
    echo.
    pause
    exit /b 1
)

%PYRUN% -c "import PySide6, qrcode, PIL" >nul 2>nul
if errorlevel 1 (
    echo.
    echo   [*] 首次运行，正在安装依赖，大约 80 MB，只需一次...
    echo.
    %PYRUN% -m pip install --disable-pip-version-check -r "%~dp0requirements.txt"
    if errorlevel 1 (
        echo.
        echo   [x] 依赖安装失败。请检查网络后重试，或手动执行：
        echo       %PYRUN% -m pip install -r requirements.txt
        echo.
        pause
        exit /b 1
    )
)

rem ============ 3. 启动 ============
if defined MD_DEBUG (
    echo   Python : %PYRUN%
    echo   工作目录: %~dp0
    echo.
    %PYRUN% "%~dp0run.py"
    echo.
    echo   程序已退出，按任意键关闭窗口。
    pause >nul
    exit /b
)

if defined PYW (
    start "" %PYW% "%~dp0run.py"
) else (
    start "" %PYRUN% "%~dp0run.py"
)
exit /b 0
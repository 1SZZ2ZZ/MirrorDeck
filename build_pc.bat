@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem ===================== MirrorDeck PC 端打包 =====================
rem 产物：dist\pc\MirrorDeck\MirrorDeck.exe（多文件，整个目录一起分发）
rem 想发单文件压缩包就把 dist\pc\MirrorDeck 整个压成 zip，别用 onefile：
rem onefile 每次启动都要解压 90MB 到临时目录，冷启动要等三四秒。

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [x] 找不到 .venv，先跑一次 run.bat 把环境装好
    pause
    exit /b 1
)

echo.
echo [1/5] 检查 PyInstaller
"%PY%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo      没装，正在安装...
    "%PY%" -m pip install --quiet --upgrade pyinstaller
    if errorlevel 1 (
        echo [x] PyInstaller 安装失败
        pause
        exit /b 1
    )
)

echo [2/5] 打包
rem 程序开着会占住 dist 里的旧文件，PyInstaller 清目录时会失败
tasklist /fi "imagename eq MirrorDeck.exe" 2>nul | find /i "MirrorDeck.exe" >nul
if not errorlevel 1 (
    echo      检测到 MirrorDeck 正在运行，先关掉它
    taskkill /f /im MirrorDeck.exe >nul 2>nul
    timeout /t 1 >nul
)
rem 上一版跑起来的 adb / scrcpy 还攥着 _internal 里的文件，不清掉删不动旧目录
taskkill /f /im adb.exe >nul 2>nul
taskkill /f /im scrcpy.exe >nul 2>nul
timeout /t 1 >nul
"%PY%" -m PyInstaller --noconfirm --clean --distpath dist\pc --workpath build\pc MirrorDeck.spec
if errorlevel 1 (
    echo [x] 打包失败，看上面的报错
    pause
    exit /b 1
)

echo [3/5] 瘦身
"%PY%" tools\slim_pack.py dist\pc\MirrorDeck
if errorlevel 1 (
    echo [!] 瘦身没跑成，包还能用，只是体积大
)

echo [4/5] 可选压缩 numpy OpenBLAS
"%PY%" tools\upx_openblas.py dist\pc\MirrorDeck

echo [5/5] 压一个分发 zip
"%PY%" tools\make_dist_zip.py dist\pc\MirrorDeck

echo.
echo 完成：dist\pc\MirrorDeck\MirrorDeck.exe
echo 分发时整个 MirrorDeck 文件夹一起打包（缺 DLL 就起不来）。
echo.
pause

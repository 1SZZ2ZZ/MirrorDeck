@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo   MirrorDeck 安装包构建
echo ============================================
echo.

if not exist "dist\pc\MirrorDeck\MirrorDeck.exe" (
  echo [x] 未找到 dist\pc\MirrorDeck\MirrorDeck.exe
  echo     请先运行 build_pc.bat 生成 onedir 产物。
  pause
  exit /b 1
)

set "ISCC=D:\软件\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo [x] 未找到 Inno Setup 编译器 ISCC.exe
  pause
  exit /b 1
)

echo [1/3] 结束正在运行的实例...
taskkill /f /im MirrorDeck.exe >nul 2>&1
taskkill /f /im adb.exe >nul 2>&1
taskkill /f /im scrcpy.exe >nul 2>&1

echo [2/3] 修正语言文件编码...
powershell -NoProfile -Command "& { $p = 'installer\ChineseSimplified.isl'; $r = (Resolve-Path $p); $t = [IO.File]::ReadAllText($r, [Text.Encoding]::UTF8); [IO.File]::WriteAllText($r, $t, (New-Object Text.UTF8Encoding $true)) }"

echo [3/3] 编译安装包...
if not exist build mkdir build
powershell -NoProfile -Command "$l = (Select-String -Path 'app\paths.py' -Pattern '^VERSION').Line; $v = ($l -split '\"')[1]; Set-Content -Path 'build\ver.txt' -Value $v -Encoding ASCII"
set /p VER=<build\ver.txt
if not defined VER set "VER=1.6.1"
echo [i] 版本 %VER%
"%ISCC%" "/DAppVersion=%VER%" "installer\MirrorDeck.iss"
if errorlevel 1 (
  echo.
  echo [x] 编译失败，请查看上方日志。
  pause
  exit /b 1
)

echo.
for %%F in ("dist\MirrorDeck-Setup-v*.exe") do echo [OK] %%~nxF  %%~zF 字节
echo 输出目录：%~dp0dist
pause

@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "TC=D:\AndroidToolchain"

REM ---- JDK 17：JAVA_HOME 可能指向一个已经被删掉的目录，先验证 ----------------
if defined JAVA_HOME if not exist "%JAVA_HOME%\bin\java.exe" set "JAVA_HOME="
if not defined JAVA_HOME if exist "%TC%\jdk-17.0.21.1+2\bin\java.exe" set "JAVA_HOME=%TC%\jdk-17.0.21.1+2"
if not defined JAVA_HOME (
  echo [x] 没有可用的 JDK 17。请安装 JDK 17 并把 JAVA_HOME 指向它。
  goto fail
)
echo [i] JDK: %JAVA_HOME%

REM ---- Android SDK -----------------------------------------------------------
if defined ANDROID_HOME if not exist "%ANDROID_HOME%\platforms\android-34" set "ANDROID_HOME="
if not defined ANDROID_HOME if exist "%TC%\sdk\platforms\android-34" set "ANDROID_HOME=%TC%\sdk"
if not defined ANDROID_HOME (
  echo [x] 没有可用的 Android SDK（需要 platform 34 + build-tools 34.0.0）。
  goto fail
)
echo [i] SDK: %ANDROID_HOME%

if not exist local.properties (
  powershell -NoProfile -Command "$s='%ANDROID_HOME%'.Replace('\','\\'); Set-Content -Path 'local.properties' -Value ('sdk.dir=' + $s) -Encoding ASCII"
)

echo [1/2] 编译 release APK ...
call gradlew.bat assembleRelease --console=plain
if errorlevel 1 goto fail

echo [2/2] 复制到 dist ...
if not exist "..\dist" mkdir "..\dist"
if not exist "build" mkdir "build"
powershell -NoProfile -Command "$m = Select-String -Path 'app\build.gradle.kts' -Pattern 'versionName'; $v = ($m.Line -split '\"')[1]; Set-Content -Path 'build\ver.txt' -Value $v -Encoding ASCII"
set /p VER=<build\ver.txt
copy /y "app\build\outputs\apk\release\app-release.apk" "..\dist\MirrorDeck-v%VER%.apk" >nul
if errorlevel 1 goto fail

echo.
echo 完成： %~dp0..\dist\MirrorDeck-v%VER%.apk
exit /b 0

:fail
echo.
echo 打包失败，看上面的报错。
exit /b 1

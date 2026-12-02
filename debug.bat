@echo off
rem 调试模式：保留控制台窗口，能看到 Python 输出与报错
setlocal
cd /d "%~dp0"
set "MD_DEBUG=1"
call "%~dp0run.bat"
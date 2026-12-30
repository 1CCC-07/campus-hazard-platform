@echo off
setlocal DisableDelayedExpansion
python -E -B -X utf8 "%~dp0launch.py" %*
if not errorlevel 1 exit /b 0
echo.
echo Offline demo failed. Check Python, package files and port 8000.
pause
exit /b 1

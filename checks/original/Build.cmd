@echo off
setlocal
cd /d "%~dp0" || exit /b 1
vendor\python\python.exe -I -B -u -X utf8 build.py %*
if errorlevel 1 (
  echo Build failed. Check the error above.
  pause
  exit /b 1
)
if not defined HEAD_BUILD_NO_OPEN if "%~1"=="" start "" explorer.exe "%CD%\dist"


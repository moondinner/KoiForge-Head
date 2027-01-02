@echo off
setlocal
set "K05_HOME=%USERPROFILE%\KoiForgeHead"
if exist "%~dp0launch_portable.py" set "K05_HOME=%LOCALAPPDATA%\KoiForgeHeadPortable\source-v1"
py -3.14 -B -X utf8 "%~dp0apps\head\backend\k05\setup_k05.py" --home "%K05_HOME%" %*
if errorlevel 1 pause

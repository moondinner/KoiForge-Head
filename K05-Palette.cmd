@echo off
setlocal
set "K05=%~dp0apps\head\backend\k05"
if not exist "%K05%\export.py" set "K05=%~dp0"
if not defined K05_PYTHON if exist "%~dp0launch_portable.py" set "K05_PYTHON=%LOCALAPPDATA%\KoiForgeHeadPortable\source-v1\k05-python\Scripts\python.exe"
if not defined K05_PYTHON set "K05_PYTHON=%USERPROFILE%\KoiForgeHead\k05-python\Scripts\python.exe"
if not exist "%K05_PYTHON%" set "K05_PYTHON=python"
"%K05_PYTHON%" -B -X utf8 "%K05%\export.py" %*
if errorlevel 1 pause

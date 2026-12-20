@echo off
setlocal
chcp 65001 >nul
if "%~1"=="" (
  echo Перетащите чистый японский ISO игры на install.cmd.
  exit /b 2
)
set "INPUT_ISO=%~f1"
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -B tools\project.py build --input "%INPUT_ISO%"
) else (
  py -3 -B tools\project.py build --input "%INPUT_ISO%"
)
exit /b %errorlevel%

@echo off
setlocal
tasklist /FI "IMAGENAME eq acad.exe" /NH | findstr /I /C:"acad.exe" >nul
if not errorlevel 1 (
 echo Save work and close AutoCAD before running setup.
 pause
 exit /b 1
)
set "PY=%USERPROFILE%\autocad-mcp-pro-env\Scripts\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
 echo Create the Python environment described in README.md first.
 pause
 exit /b 1
)
"%PY%" -B "%~dp0install.py"
if errorlevel 1 echo Setup incomplete. Check the message above.
pause

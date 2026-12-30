@echo off
rem Double-click to update MatNexus. Extract the whole zip first.
if not exist "%~dp0run_update.ps1" goto missing
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_update.ps1" %*
exit /b %errorlevel%

:missing
echo.
echo  Files are missing. Extract the whole zip to a folder first,
echo  then double-click this file in that folder.
echo.
pause
exit /b 1

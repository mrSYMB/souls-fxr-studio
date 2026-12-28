@echo off
cd /d "%~dp0"
python -m souls_fxr_studio %*
if errorlevel 1 pause

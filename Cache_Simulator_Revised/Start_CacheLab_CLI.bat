@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3 cli.py shell
goto finished
:use_python
python cli.py shell
:finished
if errorlevel 1 pause

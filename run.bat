@echo off
REM Launch ScreenReader (shows a console window; use ScreenReader.vbs for a silent start)
cd /d "%~dp0"
python screenreader.py %*

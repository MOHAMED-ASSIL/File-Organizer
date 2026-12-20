@echo off
rem Double-click to open the File Organizer window.
cd /d "%~dp0"
start "" pythonw -m file_organizer gui %*

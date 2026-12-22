@echo off
rem Double-click to open the ASR curation dashboard (audio + saved spot-checks). Keep this window open while using it.
cd /d "%~dp0"
python dashboard_app.py out
if errorlevel 1 pause

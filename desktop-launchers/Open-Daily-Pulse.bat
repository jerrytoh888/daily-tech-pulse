@echo off
cd /d "%~dp0\.."
python fetch_and_analyze.py --force
start "" "reports\latest.html"

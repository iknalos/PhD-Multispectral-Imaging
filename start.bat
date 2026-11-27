@echo off
REM PhD spectral-imaging list (US + Nordic) -> http://localhost:5210
cd /d "%~dp0"
python build_data.py
echo.
echo Checking Nordic universities for new PhD openings (about 30 seconds)...
python check_openings.py --no-notify
echo.
start "" http://localhost:5210/
python -m http.server 5210 --bind 127.0.0.1 --directory site

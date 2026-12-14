@echo off
setlocal
cd /d "%~dp0" || exit /b 1
uv run --locked streamlit run main.py %*
exit /b %errorlevel%

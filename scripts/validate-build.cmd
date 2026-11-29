@echo off
setlocal
set SCRIPT_DIR=%~dp0

pip install --user --break-system-packages --quiet jinja2
if errorlevel 1 exit /b 1

python "%SCRIPT_DIR%generate_skill_docs.py"
if errorlevel 1 exit /b 1

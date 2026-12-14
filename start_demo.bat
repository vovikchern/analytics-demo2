@echo off
chcp 65001 >nul
title Analytics Demo
cd /d "%~dp0"

set "PY="

if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

if not defined PY (
    python --version >nul 2>nul
    if not errorlevel 1 set "PY=python"
)

if not defined PY (
    py --version >nul 2>nul
    if not errorlevel 1 set "PY=py"
)

if not defined PY (
    echo Python не найден. Установите его с https://www.python.org/downloads/
    echo и отметьте галочку "Add python.exe to PATH" при установке.
    pause
    exit /b 1
)

%PY% -c "import openpyxl" >nul 2>nul
if errorlevel 1 (
    echo Первый запуск: устанавливаю зависимости из requirements.txt...
    %PY% -m pip install --quiet -r requirements.txt
)

echo Запуск демо-портала: http://127.0.0.1:8000
echo Закройте это окно, чтобы остановить сервер.
%PY% demo_server.py
pause

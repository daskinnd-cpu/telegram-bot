@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo Сначала запустите setup.bat в этой папке.
    pause
    exit /b 1
)

if not exist ".env" (
    echo Нет файла .env — скопируйте .env.example в .env и заполните BOT_TOKEN.
    pause
    exit /b 1
)

call "%~dp0venv\Scripts\activate.bat"
echo Запуск бота...
python bot.py
pause

@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === belokovs_nail_booking_bot — установка ===
echo Папка: %CD%
echo.

set "HAS_PY=0"
where py >nul 2>&1 && set "HAS_PY=1"
set "HAS_PYTHON=0"
where python >nul 2>&1 && set "HAS_PYTHON=1"

if "%HAS_PY%"=="0" if "%HAS_PYTHON%"=="0" (
    echo [ОШИБКА] Не найдены команды py и python.
    echo Установите Python 3.12+: https://www.python.org/downloads/
    echo В установщике включите галочку "Add python.exe to PATH"
    echo Закройте и снова откройте PowerShell, затем запустите setup.bat
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    echo Создаю виртуальное окружение venv...
    if "%HAS_PY%"=="1" (
        py -3 -m venv venv
    ) else (
        python -m venv venv
    )
    if errorlevel 1 (
        echo Не удалось создать venv.
        pause
        exit /b 1
    )
)

call "%~dp0venv\Scripts\activate.bat"
echo Обновляю pip...
python -m pip install --upgrade pip
echo Ставлю зависимости...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo Ошибка pip.
    pause
    exit /b 1
)

if not exist ".env" (
    copy /Y ".env.example" ".env" >nul
    echo Создан файл .env — откройте его и укажите BOT_TOKEN и ADMIN_ID.
) else (
    echo Файл .env уже есть.
)

echo.
echo Готово. Запуск: run.bat
pause

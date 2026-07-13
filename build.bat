@echo off
chcp 65001 >nul
setlocal
echo ============================================
echo   Сборка MIP (Map in Pocket)
echo ============================================
echo.
REM --- 1. Проверка окружения ---
where python >nul 2>&1
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в PATH.
    pause & exit /b 1
)
python -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo [!] PyInstaller не установлен. Ставлю...
    pip install pyinstaller
    if errorlevel 1 (
        echo [ОШИБКА] Не удалось установить PyInstaller.
        pause & exit /b 1
    )
)
REM --- 2. Чистка прошлой сборки ---
echo [1/3] Чищу прошлую сборку...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
REM --- 3. Сборка .exe ---
echo [2/3] Собираю MIP.exe (это займёт пару минут)...
pyinstaller mip.spec --noconfirm
if errorlevel 1 (
    echo.
    echo [ОШИБКА] Сборка .exe провалилась.
    pause & exit /b 1
)
if not exist "dist\MIP.exe" (
    echo [ОШИБКА] dist\MIP.exe не создан.
    pause & exit /b 1
)
echo     OK: dist\MIP.exe
REM --- 4. Сборка установщика ---
echo [3/3] Собираю установщик...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" (
    echo.
    echo [!] Inno Setup не найден — установщик не собран.
    echo     Скачай: https://jrsoftware.org/isdl.php
    echo     Готовый .exe лежит в dist\MIP.exe — им можно пользоваться.
    pause & exit /b 0
)
"%ISCC%" installer.iss
if errorlevel 1 (
    echo [ОШИБКА] Сборка установщика провалилась.
    pause & exit /b 1
)
echo.
echo ============================================
echo   ГОТОВО
echo ============================================
echo   Программа:    dist\MIP.exe
echo   Установщик:   installer\MIP-1.0.0-setup.exe
echo.
pause
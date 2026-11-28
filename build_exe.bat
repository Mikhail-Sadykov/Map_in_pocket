@echo off
setlocal

set "APP_VERSION=1.1.0"

echo ============================================
echo   Building MIP.exe %APP_VERSION% (no installer)
echo ============================================
echo.

REM --- 1. Environment check ---
echo [1/3] Checking environment...
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    pause & exit /b 1
)
python -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo     [!] PyInstaller not installed. Installing...
    python -m pip install pyinstaller
    if errorlevel 1 (
        echo [ERROR] Failed to install PyInstaller.
        pause & exit /b 1
    )
)
echo     OK

REM --- 2. Remove previous exe ---
REM build\ is NOT deleted: it is PyInstaller's cache, keeping it makes
REM repeated builds much faster. For a clean build run: build_exe.bat clean
echo [2/3] Removing previous exe...
if /i "%~1"=="clean" (
    echo     Clean build requested: removing build cache...
    if exist build rmdir /s /q build
)
tasklist /fi "imagename eq MIP.exe" 2>nul | find /i "MIP.exe" >nul
if not errorlevel 1 (
    echo     [!] MIP.exe is running and locks dist\MIP.exe.
    choice /c YN /m "    Close MIP.exe now"
    if errorlevel 2 (
        echo [ERROR] Close MIP.exe and run the build again.
        pause & exit /b 1
    )
    taskkill /im MIP.exe /f >nul
    timeout /t 1 /nobreak >nul
)
if exist "dist\MIP.exe" del /q "dist\MIP.exe"
if exist "dist\MIP.exe" (
    echo [ERROR] Cannot delete dist\MIP.exe - file is in use.
    pause & exit /b 1
)
echo     OK

REM --- 3. Build .exe ---
echo [3/3] Building MIP.exe (this takes a couple of minutes)...
python -m PyInstaller mip.spec --noconfirm
if errorlevel 1 (
    echo.
    echo [ERROR] .exe build failed.
    pause & exit /b 1
)
if not exist "dist\MIP.exe" (
    echo [ERROR] dist\MIP.exe was not created.
    pause & exit /b 1
)
echo     OK: dist\MIP.exe

echo.
echo ============================================
echo   DONE
echo ============================================
echo   Application:  dist\MIP.exe
echo.
pause

@echo off
setlocal

set "APP_VERSION=1.1.0"
set "SETUP_NAME=installer\MIP-%APP_VERSION%-setup.exe"

echo ============================================
echo   Building MIP (Map in Pocket) %APP_VERSION%
echo ============================================
echo.

REM --- 1. Environment check ---
echo [1/4] Checking environment...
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

REM --- 2. Clean previous build ---
echo [2/4] Cleaning previous build...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist "%SETUP_NAME%" del /q "%SETUP_NAME%"
echo     OK

REM --- 3. Build .exe ---
echo [3/4] Building MIP.exe (this takes a couple of minutes)...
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

REM --- 4. Build installer ---
echo [4/4] Building installer...
set "ISCC=%LocalAppData%\Programs\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" (
    echo.
    echo [!] Inno Setup not found - installer not built.
    echo     Download: https://jrsoftware.org/isdl.php
    echo     The standalone .exe is ready at dist\MIP.exe
    pause & exit /b 0
)
"%ISCC%" /DAppVersion=%APP_VERSION% installer.iss
if errorlevel 1 (
    echo [ERROR] Installer build failed.
    pause & exit /b 1
)
if not exist "%SETUP_NAME%" (
    echo [ERROR] %SETUP_NAME% was not created.
    pause & exit /b 1
)
echo     OK: %SETUP_NAME%

echo.
echo ============================================
echo   DONE
echo ============================================
echo   Application:  dist\MIP.exe
echo   Installer:    %SETUP_NAME%
echo.
pause

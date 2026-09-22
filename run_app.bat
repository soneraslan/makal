@echo off
setlocal
cd /d "%~dp0"

rem Use only the project virtual environment so globally installed packages
rem cannot make a clean-machine run look successful by accident.
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Proje ortami bulunamadi.
    echo Ilk kurulum icin PowerShell'de su komutu calistirin:
    echo   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
    exit /b 1
)
set "PYTHON_EXE=.venv\Scripts\python.exe"

rem Do not terminate an unrelated process merely because it uses the default port.
call :port_in_use
if not errorlevel 1 (
    echo.
    echo Port 8000 zaten baska bir islem tarafindan kullaniliyor.
    echo Calisan uygulamayi kapatin veya .env dosyasinda PORT degerini degistirin.
    exit /b 1
)

echo.
echo ====================================================
echo Uygulama baslatiliyor...
echo ====================================================
%PYTHON_EXE% app.py
set "APP_EXIT=%ERRORLEVEL%"

echo.
echo Uygulama kapandi. Cikis kodu: %APP_EXIT%
exit /b %APP_EXIT%

:port_in_use
netstat -ano -p tcp | findstr /R /C:":8000 .*LISTENING" >nul
exit /b %ERRORLEVEL%

@echo off
rem Yerel gelistirme icin baslatma dosyasi.
rem Visual Components programi Windows'a PYTHONHOME / PYTHONPATH tanimliyor
rem ve bu ayarlar Python 3.12'yi bozuyor. Burada yalnizca bu pencere icin kapatilir;
rem Windows ayarlarina ve Visual Components'a dokunulmaz.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONHOME=
set PYTHONPATH=

set "PY312=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
rem Sanal ortam kisa bir yolda tutulur (Windows'un 260 karakter dosya yolu siniri yuzunden).
set "VENV=%LOCALAPPDATA%\venvs\cv-eslestirme"

if not exist "%PY312%" (
    echo Python 3.12 bulunamadi: %PY312%
    pause
    exit /b 1
)

if not exist "%VENV%\Scripts\python.exe" (
    echo Sanal ortam olusturuluyor: %VENV%
    "%PY312%" -m venv "%VENV%" || (pause & exit /b 1)
)

echo Paketler kontrol ediliyor...
"%VENV%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || (pause & exit /b 1)

if "%ADMIN_PASSWORD%"=="" set ADMIN_PASSWORD=deneme123
echo.
echo Yonetici sifresi (yerel deneme): %ADMIN_PASSWORD%
if /i not "%1"=="--tarayicisiz" start "" http://127.0.0.1:5000
"%VENV%\Scripts\python.exe" app.py
pause

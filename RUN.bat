@echo off
rem ======================================================================
rem  App Shoppe - bam dup file nay de chay.
rem  Lan dau: tu tai Python va thu vien vao thu muc .runtime trong du an
rem  (khoang 150 MB, mat vai phut). Khong cai gi vao may, khong can quyen admin.
rem  Tu lan sau: bam la chay ngay.
rem  Xoa thu muc .runtime neu muon cai lai tu dau.
rem ======================================================================
setlocal EnableExtensions
title App Shoppe
cd /d "%~dp0"

set "RT=%~dp0.runtime"
set "UVDIR=%RT%\uv"
set "UV=%RT%\uv\uv.exe"
set "VENV=%RT%\venv"
set "PY=%RT%\venv\Scripts\python.exe"
set "PYW=%RT%\venv\Scripts\pythonw.exe"
set "STAMP=%RT%\requirements.installed"

rem Moi thu cua uv (Python, bo nho tam) nam trong .runtime, khong dung Python da cai tren may.
set "UV_PYTHON_INSTALL_DIR=%RT%\python"
set "UV_CACHE_DIR=%RT%\cache"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_LINK_MODE=copy"

if not exist "%RT%" mkdir "%RT%"
if exist "%UV%" goto have_uv
echo [1/3] Dang tai cong cu cai dat (chi lan dau)...
set "APPSHOPPE_UVDIR=%UVDIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12;" ^
  "$z=Join-Path $env:TEMP 'appshoppe-uv.zip'; $d=Join-Path $env:TEMP 'appshoppe-uv';" ^
  "Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile $z;" ^
  "if (Test-Path $d) { Remove-Item -Recurse -Force $d };" ^
  "Expand-Archive -Path $z -DestinationPath $d -Force;" ^
  "$exe=Get-ChildItem -Path $d -Recurse -Filter uv.exe | Select-Object -First 1;" ^
  "if (-not $exe) { throw 'Khong thay uv.exe trong file tai ve' };" ^
  "New-Item -ItemType Directory -Force -Path $env:APPSHOPPE_UVDIR | Out-Null;" ^
  "Copy-Item $exe.FullName (Join-Path $env:APPSHOPPE_UVDIR 'uv.exe') -Force;" ^
  "Remove-Item $z -Force; Remove-Item -Recurse -Force $d"
if not exist "%UV%" goto fail
:have_uv

if exist "%PY%" goto have_python
echo [2/3] Dang tai Python 3.12 (chi lan dau)...
"%UV%" venv --python 3.12 "%VENV%"
if errorlevel 1 goto fail
if not exist "%PY%" goto fail
:have_python

rem Cai thu vien lan dau, hoac khi requirements.txt thay doi (co ban moi).
fc /b "requirements.txt" "%STAMP%" >nul 2>&1
if not errorlevel 1 goto check_libs
echo [3/3] Dang cai thu vien (lan dau hoac khi co ban moi)...
"%UV%" pip install --python "%PY%" -r requirements.txt
if errorlevel 1 goto fail
copy /y "requirements.txt" "%STAMP%" >nul

:check_libs
"%PY%" -c "import PySide6.QtWidgets, playwright, requests, openpyxl, PIL, cryptography" >nul 2>&1
if not errorlevel 1 goto ready
echo Thu vien bi loi, dang cai lai...
"%UV%" pip install --python "%PY%" --reinstall -r requirements.txt
if errorlevel 1 goto fail
"%PY%" -c "import PySide6.QtWidgets, playwright, requests, openpyxl, PIL, cryptography"
if errorlevel 1 goto fail
copy /y "requirements.txt" "%STAMP%" >nul

:ready
if /i "%~1"=="--setup-only" goto setup_done
if /i "%~1"=="--console" goto run_console
start "" "%PYW%" "%~dp0run.py" %*
exit /b 0

:run_console
rem Chay kem cua so den de xem loi (dung khi app khong mo len).
"%PY%" "%~dp0run.py"
pause
exit /b 0

:setup_done
echo San sang.
exit /b 0

:fail
echo.
echo ================== LOI ==================
echo Khong chuan bi duoc moi truong chay App Shoppe.
echo - Kiem tra ket noi mang roi bam RUN.bat lai.
echo - Van loi: xoa thu muc .runtime trong du an roi bam RUN.bat lai.
echo - Van loi: chup man hinh cua so nay gui cho nguoi ho tro.
echo.
if defined CI exit /b 1
pause
exit /b 1

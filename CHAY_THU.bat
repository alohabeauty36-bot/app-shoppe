@echo off
rem Chay thu App Shoppe co trang dang nhap, noi vao may chu gia lap tren may nay.
rem Khong can API that. Dong app la may chu gia lap tu dung.
setlocal
cd /d "%~dp0"
call "%~dp0RUN.bat" --setup-only
if not exist "%~dp0.runtime\venv\Scripts\pythonw.exe" exit /b 1
start "" "%~dp0.runtime\venv\Scripts\pythonw.exe" "%~dp0tools\mock_api.py" --with-app
exit /b 0

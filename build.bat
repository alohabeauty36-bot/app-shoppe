@echo off
REM Dong goi thanh thu muc dist\AppShoppe (chay AppShoppe.exe)
python -m pip install -r requirements-dev.txt || exit /b 1
python -m PyInstaller --noconfirm --clean --windowed --name AppShoppe --icon app_shoppe\assets\app.ico --add-data "app_shoppe\assets;app_shoppe\assets" --collect-submodules app_shoppe --collect-all playwright run.py || exit /b 1
xcopy /E /I /Y chrome-extension dist\AppShoppe\chrome-extension >nul
echo.
echo Xong: dist\AppShoppe\AppShoppe.exe

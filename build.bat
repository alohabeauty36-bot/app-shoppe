@echo off
REM Dong goi thanh thu muc dist\AppShoppe (chay AppShoppe.exe)
python -m pip install -r requirements-dev.txt || exit /b 1
python -m PyInstaller --noconfirm --clean --windowed --name AppShoppe --collect-submodules app_shoppe --collect-all playwright run.py || exit /b 1
echo.
echo Xong: dist\AppShoppe\AppShoppe.exe

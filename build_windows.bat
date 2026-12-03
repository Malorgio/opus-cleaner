@echo off
REM Gera dist\OpusCleaner.exe (arquivo unico, sem janela de console).
REM Rode esta pasta no Windows: build_windows.bat
python -m venv .venv-win
call .venv-win\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name OpusCleaner ^
  --icon assets\icon.ico --add-data "assets;assets" ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.Qt3DCore ^
  opus_cleaner.py
echo.
echo Pronto: dist\OpusCleaner.exe
pause

@echo off
cd /d "%~dp0tubelite-cli"
echo Building TubeWork.exe standalone desktop app...
py -m pip install pyinstaller --quiet
py -m PyInstaller --noconfirm --onefile --noconsole --name TubeWork ^
  --add-data "tubelite\web;tubelite\web" ^
  tubelite\__main__.py
echo.
echo Done! Standalone app created at: %cd%\dist\TubeWork.exe
pause

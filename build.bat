@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv python -m venv .venv
.venv\Scripts\python -m pip install -q -r requirements.txt || exit /b 1
.venv\Scripts\python -m PyInstaller GochimPDF.spec --noconfirm --clean --distpath . --workpath build || exit /b 1
rmdir /s /q build
for /f %%v in ('.venv\Scripts\python -c "import sys; sys.path.insert(0, 'src'); from core.paths import VERSION; print(VERSION)"') do set VER=%%v
.venv\Scripts\python -c "import shutil; shutil.make_archive(r'GochimPDF-%VER%', 'zip', '.', '고침 PDF')"
set NSIS=
for %%p in ("%ProgramFiles(x86)%\NSIS\makensis.exe" "%ProgramFiles%\NSIS\makensis.exe") do if exist %%p set NSIS=%%~p
if not defined NSIS for /f "delims=" %%p in ('dir /s /b "%LOCALAPPDATA%\electron-builder\Cache\nsis\makensis.exe" 2^>nul') do if not defined NSIS set NSIS=%%p
if defined NSIS ("%NSIS%" /V2 /INPUTCHARSET UTF8 /DVER=%VER% installer.nsi || exit /b 1) else echo 설치 파일은 만들지 못했습니다. NSIS(https://nsis.sourceforge.io)를 설치한 뒤 다시 실행하세요.
echo.
echo 완료: "%~dp0고침 PDF\고침 PDF.exe"
echo 배포용: "%~dp0GochimPDF-%VER%.zip"
if defined NSIS echo 설치 파일: "%~dp0GochimPDF-Setup-%VER%.exe"

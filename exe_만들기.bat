@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==== 영상메이커 exe 만들기 ====
echo.
where python >nul 2>nul || (echo [오류] Python이 없습니다. python.org 에서 설치하세요. "Add to PATH" 체크 필수. & pause & exit /b 1)

echo [1/3] 필요한 라이브러리 설치 중...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt pyinstaller || (echo [오류] 설치 실패 & pause & exit /b 1)

set EXTRA=
if exist ffmpeg.exe if exist ffprobe.exe (
  echo      ffmpeg.exe 를 exe 안에 함께 넣습니다.
  set EXTRA=--add-binary "ffmpeg.exe;." --add-binary "ffprobe.exe;."
)
set ICON=
if exist icon.ico set ICON=--icon icon.ico

echo [2/3] exe 만드는 중... (1~3분)
python -m PyInstaller --noconfirm --clean --onefile --windowed --name VideoMaker %ICON% %EXTRA% ^
  --collect-data gtts --collect-data certifi ^
  --hidden-import video_maker --hidden-import image_gen --hidden-import motion ^
  gui.py || (echo [오류] exe 만들기 실패 & pause & exit /b 1)

echo [3/3] 정리 중...
rmdir /s /q build 2>nul
del /q VideoMaker.spec 2>nul
echo.
echo 완료!  dist\VideoMaker.exe 가 만들어졌습니다.
if "%EXTRA%"=="" echo 참고: ffmpeg.exe, ffprobe.exe 를 VideoMaker.exe 옆에 두거나 PC에 ffmpeg를 설치하세요.
explorer dist
pause

@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%CD%"

if not exist "%ROOT%\vendor\yt-dlp.exe" (
    echo ERROR: vendor\yt-dlp.exe is missing.
    goto :fail
)
if not exist "%ROOT%\vendor\ffmpeg.exe" (
    echo ERROR: vendor\ffmpeg.exe is missing.
    goto :fail
)

set "CUR_VER=2.5"
for /f "usebackq delims=" %%V in (`python -c "import msdownloader; print(msdownloader.__version__)"`) do set "CUR_VER=%%V"

echo ============================================================
echo MS Downloader Windows Packager - Current: v%CUR_VER%
echo ============================================================
set "NEW_VER="
set /p "NEW_VER=Enter version number [press Enter to keep %CUR_VER%]: "
if "%NEW_VER%"=="" set "NEW_VER=%CUR_VER%"
if not "%NEW_VER%"=="%CUR_VER%" (
    echo Updating version to v%NEW_VER%...
    python -m msdownloader.bump_version "%NEW_VER%"
    if errorlevel 1 goto :fail
)
set "CUR_VER=%NEW_VER%"
echo Building MS Downloader v%CUR_VER%...

echo [1/4] Generating MS Downloader icons, .ico, and banner...
python -m msdownloader.icons
if errorlevel 1 goto :fail
copy /y "%ROOT%\assets\msdownloader.ico" "%ROOT%\build\msdownloader.ico" >nul

echo [2/4] Building native messaging host (msdownloader_host.exe)...
python -m PyInstaller --noconfirm --clean --onefile --console ^
    --name msdownloader_host ^
    --icon "%ROOT%\assets\msdownloader.ico" ^
    --distpath "%ROOT%\dist\payload" ^
    --workpath "%ROOT%\build\host" ^
    --specpath "%ROOT%\build\specs" ^
    --exclude-module tkinter ^
    --exclude-module PIL ^
    --exclude-module pystray ^
    --exclude-module requests ^
    --exclude-module numpy ^
    --exclude-module pygame ^
    --exclude-module yt_dlp ^
    --exclude-module imageio_ffmpeg ^
    "%ROOT%\msdownloader\native_host.py"
if errorlevel 1 goto :fail

echo [3/4] Building main desktop app (MSDownloader.exe)...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name MSDownloader ^
    --icon "%ROOT%\assets\msdownloader.ico" ^
    --distpath "%ROOT%\dist\payload" ^
    --workpath "%ROOT%\build\app" ^
    --specpath "%ROOT%\build\specs" ^
    --hidden-import pystray._win32 ^
    --hidden-import PIL._tkinter_finder ^
    --collect-submodules pystray ^
    --add-data "%ROOT%\extension;extension" ^
    --add-data "%ROOT%\extension-firefox;extension-firefox" ^
    --add-data "%ROOT%\assets;assets" ^
    --exclude-module numpy ^
    --exclude-module pygame ^
    --exclude-module pymupdf ^
    --exclude-module onnxruntime ^
    --exclude-module yt_dlp ^
    --exclude-module imageio_ffmpeg ^
    "%ROOT%\msdownloader\app.py"
if errorlevel 1 goto :fail

copy /y "%ROOT%\assets\msdownloader.ico" "%ROOT%\dist\payload\msdownloader.ico" >nul
xcopy /e /i /y /q "%ROOT%\extension" "%ROOT%\dist\payload\extension" >nul
xcopy /e /i /y /q "%ROOT%\extension-firefox" "%ROOT%\dist\payload\extension-firefox" >nul
if not exist "%ROOT%\dist\payload\bin" mkdir "%ROOT%\dist\payload\bin"
copy /y "%ROOT%\vendor\yt-dlp.exe" "%ROOT%\dist\payload\bin\yt-dlp.exe" >nul
copy /y "%ROOT%\vendor\ffmpeg.exe" "%ROOT%\dist\payload\bin\ffmpeg.exe" >nul

echo [4/4] Building all-in-one GUI installer (dist\MSDownloader-Setup.exe)...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name MSDownloader-Setup ^
    --icon "%ROOT%\assets\msdownloader.ico" ^
    --distpath "%ROOT%\dist" ^
    --workpath "%ROOT%\build\setup" ^
    --specpath "%ROOT%\build\specs" ^
    --add-data "%ROOT%\dist\payload;payload" ^
    --exclude-module numpy ^
    --exclude-module pygame ^
    --exclude-module pymupdf ^
    --exclude-module onnxruntime ^
    --exclude-module PIL ^
    --exclude-module pystray ^
    --exclude-module requests ^
    --exclude-module yt_dlp ^
    --exclude-module imageio_ffmpeg ^
    "%ROOT%\msdownloader\installer.py"
if errorlevel 1 goto :fail

copy /y "%ROOT%\dist\payload\MSDownloader.exe" "%ROOT%\dist\MSDownloader.exe" >nul
copy /y "%ROOT%\dist\payload\msdownloader_host.exe" "%ROOT%\dist\msdownloader_host.exe" >nul
if not exist "%ROOT%\dist\bin" mkdir "%ROOT%\dist\bin"
copy /y "%ROOT%\vendor\yt-dlp.exe" "%ROOT%\dist\bin\yt-dlp.exe" >nul
copy /y "%ROOT%\vendor\ffmpeg.exe" "%ROOT%\dist\bin\ffmpeg.exe" >nul

echo.
echo ============================================================
echo BUILD COMPLETE - MS Downloader v%CUR_VER%:
echo   Installer : dist\MSDownloader-Setup.exe
echo   App EXE   : dist\MSDownloader.exe
echo   Host EXE  : dist\msdownloader_host.exe
echo   Engines   : dist\bin\yt-dlp.exe + dist\bin\ffmpeg.exe
echo ============================================================
exit /b 0

:fail
echo.
echo Build failed! Check the error output above.
exit /b 1

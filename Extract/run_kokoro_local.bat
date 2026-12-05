@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================================
echo  Lexicon - Kokoro-82M Word MP3 Generator
echo ============================================================
echo.

cd /d "%~dp0\.."

REM Check Python 3.12, and auto-install via `py install 3.12` if missing
py -3.12 -c "import sys; assert sys.version_info[:2]==(3,12)" >nul 2>&1
if errorlevel 1 (
    echo Python 3.12 not found. Installing Python 3.12 via py install...
    py install 3.12
    if errorlevel 1 (
        echo [ERROR] Could not install Python 3.12 automatically.
        echo Please run manually: py install 3.12
        pause
        exit /b 1
    )
)

echo Using Python 3.12:
py -3.12 --version
echo.

echo [1/4] Installing required Python packages: kokoro-onnx, lameenc, numpy...
py -3.12 -m pip install --upgrade kokoro-onnx lameenc numpy
if errorlevel 1 (
    echo [ERROR] pip install failed.
    pause
    exit /b 1
)

echo.
echo [2/4] Checking Kokoro v1.0 model files...
if not exist "Extract\tts_models" mkdir "Extract\tts_models"

if not exist "Extract\tts_models\kokoro-v1.0.onnx" (
    echo   Downloading kokoro-v1.0.onnx - 311 MB...
    curl.exe -L --fail "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx" -o "Extract\tts_models\kokoro-v1.0.onnx"
    if errorlevel 1 (
        echo [ERROR] Failed to download kokoro-v1.0.onnx
        pause
        exit /b 1
    )
)

if not exist "Extract\tts_models\voices-v1.0.bin" (
    echo   Downloading voices-v1.0.bin - 27 MB...
    curl.exe -L --fail "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin" -o "Extract\tts_models\voices-v1.0.bin"
    if errorlevel 1 (
        echo [ERROR] Failed to download voices-v1.0.bin
        pause
        exit /b 1
    )
)

set WORKERS=%NUMBER_OF_PROCESSORS%
if "%WORKERS%"=="" set WORKERS=4
if %WORKERS% GTR 8 set WORKERS=8

echo.
echo [3/4] Generating 5,844 word MP3s [af_heart US female, 48kbps, workers=%WORKERS%]...
echo       Safe to stop anytime - re-running will automatically resume.
echo.
py -3.12 -u Extract\generate_word_audio_kokoro.py --workers %WORKERS% --bitrate 48
if errorlevel 1 (
    echo [ERROR] Audio generation failed.
    pause
    exit /b 1
)

echo.
echo [4/4] Done! All MP3 files are saved in audio\words\
echo.
set /p PUSH_NOW="Push audio\words to GitHub now? [Y/N]: "
if /I "%PUSH_NOW%"=="Y" (
    git add audio\words
    git commit -m "Add Kokoro-82M US female word audio MP3s"
    git push origin dev
    git checkout main
    git checkout dev -- audio/words
    git commit -m "Add Kokoro-82M US female word audio MP3s"
    git push origin main
    git checkout dev
    echo.
    echo [SUCCESS] Pushed to both dev and main!
) else (
    echo Skipped git push. You can push audio\words later anytime.
)

echo.
pause

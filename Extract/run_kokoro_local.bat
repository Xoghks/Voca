@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================================
echo  Lexicon - Kokoro-82M (Apache 2.0) Word MP3 Generator
echo ============================================================
echo.

cd /d "%~dp0\.."

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    pause
    exit /b 1
)

where node >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js is not installed or not in PATH.
    pause
    exit /b 1
)

echo [1/4] Installing required Python packages (kokoro-onnx, lameenc, numpy)...
python -m pip install --quiet --upgrade kokoro-onnx lameenc numpy
if errorlevel 1 (
    echo [ERROR] pip install failed.
    pause
    exit /b 1
)

echo.
echo [2/4] Checking Kokoro v1.0 model files...
if not exist "Extract\tts_models" mkdir "Extract\tts_models"

if not exist "Extract\tts_models\kokoro-v1.0.onnx" (
    echo   Downloading kokoro-v1.0.onnx (311 MB)...
    curl.exe -L --fail "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx" -o "Extract\tts_models\kokoro-v1.0.onnx"
    if errorlevel 1 (
        echo [ERROR] Failed to download kokoro-v1.0.onnx
        pause
        exit /b 1
    )
)

if not exist "Extract\tts_models\voices-v1.0.bin" (
    echo   Downloading voices-v1.0.bin (27 MB)...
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
echo [3/4] Generating 5,844 word MP3s (af_heart US female, 48kbps, workers=%WORKERS%)...
echo       (Safe to stop anytime - re-running will automatically resume!)
echo.
python -u Extract\generate_word_audio_kokoro.py --workers %WORKERS% --bitrate 48
if errorlevel 1 (
    echo [ERROR] Audio generation failed.
    pause
    exit /b 1
)

echo.
echo [4/4] Done! All MP3 files are saved in audio\words\
echo.
set /p PUSH_NOW="Push audio\words to GitHub (dev and main) now? (Y/N): "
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

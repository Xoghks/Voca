@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================================
echo  Lexicon - Kokoro-82M (Apache 2.0) Word MP3 Generator
echo ============================================================
echo.

cd /d "%~dp0\.."

REM Pick a working Python (prefer 3.12 / 3.11 / 3.13 for prebuilt onnxruntime wheels, avoid Windows Store stub)
set "PY_CMD="
for %%P in ("py -3.12" "py -3.11" "py -3.13" "py -3" "python") do (
    if not defined PY_CMD (
        %%~P -c "import sys; print(sys.version)" >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=%%~P"
        )
    )
)

if not defined PY_CMD (
    echo [ERROR] Working Python not found.
    echo Please run in PowerShell: winget install Python.Python.3.12
    pause
    exit /b 1
)

echo Using Python: %PY_CMD%
%PY_CMD% --version
echo.

echo [1/4] Installing required Python packages (kokoro-onnx, lameenc, numpy)...
%PY_CMD% -m pip install --upgrade kokoro-onnx lameenc numpy
if errorlevel 1 (
    echo.
    echo [ERROR] pip install failed.
    echo If you are using Python 3.14, kokoro-onnx/onnxruntime requires Python 3.12.
    echo Run this in PowerShell once, then re-run this script:
    echo   winget install Python.Python.3.12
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
%PY_CMD% -u Extract\generate_word_audio_kokoro.py --workers %WORKERS% --bitrate 48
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

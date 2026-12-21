@echo off
REM ==========================================================================
REM  ORBIT - one click launcher
REM  Creates the virtual environment, installs the dependencies and starts
REM  the Gemini Live voice core (python agent.py).
REM ==========================================================================
setlocal
title ORBIT :: Multimodal Core
cd /d "%~dp0"

echo.
echo  ==========================================================
echo    ORBIT :: MULTIMODAL CORE - STARTING...
echo.

REM --- 1. Locate a Python interpreter ---------------------------------------
set "PYEXE="
where python >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE (
    where py >nul 2>&1 && set "PYEXE=py"
)
if not defined PYEXE (
    echo  [X] No Python interpreter was found.
    echo      Install Python 3.11 or newer and tick "Add Python to PATH"
    echo      during setup, then run this file again.
    echo.
    pause
    exit /b 1
)

REM --- 2. Create the virtual environment ------------------------------------
if exist ".venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import sys" >nul 2>&1
    if errorlevel 1 (
        echo  [~] The virtual environment is stale, rebuilding it...
        rmdir /s /q ".venv"
    )
)
if not exist ".venv\Scripts\python.exe" (
    echo  [~] Creating the ORBIT virtual environment...
    if "%PYEXE%"=="py" (
        py -3 -m venv .venv
    ) else (
        python -m venv .venv
    )
    if errorlevel 1 (
        echo  [X] Failed to create the virtual environment.
        pause
        exit /b 1
    )
)

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo  [X] Virtual environment is broken. Delete the .venv folder and run again.
    pause
    exit /b 1
)

REM --- 3. Dependencies -------------------------------------------------------
echo  [~] Installing / verifying dependencies...
"%VENV_PY%" -m pip install -r requirements.txt --quiet
if errorlevel 1 (
    echo  [X] Dependency installation failed. Scroll up for the error.
    echo      If the failure mentions a pip cache, delete the folder
    echo      "%LOCALAPPDATA%\pip\cache" and run this file again.
    pause
    exit /b 1
)

REM pywin32 needs its post install step on Windows
"%VENV_PY%" -c "import win32api" >nul 2>&1
if errorlevel 1 (
    echo  [~] Running the pywin32 post-install step...
    "%VENV_PY%" -m pywin32_postinstall -install >nul 2>&1
)

REM Playwright browsers (used by the autonomous web swarm)
if not exist "%LOCALAPPDATA%\ms-playwright" (
    "%VENV_PY%" -m playwright install chromium >nul 2>&1
)

REM --- 4. Sanity check the .env file ----------------------------------------
if not exist ".env" (
    echo  [X] No .env file was found.
    copy ".env.template" ".env" >nul
    echo      A fresh .env was created. Paste your API keys into it, then
    echo      run this file again.
    pause
    exit /b 1
)

REM --- Best-effort session retention: keep today and the previous 2 IST days --
powershell -NoProfile -Command "$ErrorActionPreference='SilentlyContinue'; $deleted=0; $bytes=[long]0; try { $line=Get-Content -LiteralPath '%~dp0.env' -ErrorAction Stop | Where-Object { $_ -match '^\s*ORBIT_DATA_DIR\s*=' } | Select-Object -Last 1; $root=if($line){ ($line -split '=',2)[1].Trim().Trim([char]34).Trim([char]39) } else { Join-Path $env:USERPROFILE 'ORBIT_Data' }; $dir=Join-Path $root 'sessions'; $tz=[TimeZoneInfo]::FindSystemTimeZoneById('India Standard Time'); $cutoff=[TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow,$tz).Date.AddDays(-2); if(Test-Path -LiteralPath $dir){ Get-ChildItem -LiteralPath $dir -File -Recurse -Force -ErrorAction SilentlyContinue | ForEach-Object { try { if([TimeZoneInfo]::ConvertTimeFromUtc($_.LastWriteTimeUtc,$tz) -lt $cutoff){ $size=$_.Length; Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop; $script:bytes += $size; $script:deleted++ } } catch {} } }; if($deleted){ $mb=($bytes/1000000).ToString('0.000',[Globalization.CultureInfo]::InvariantCulture); Write-Output ('[JANITOR] deleted {0} files, {1} MB' -f $deleted,$mb) } else { Write-Output '[JANITOR] 0 to delete' } } catch { Write-Output '[JANITOR] 0 to delete' }"

REM --- 5. Launch ORBIT -------------------------------------------------------
echo  [~] Starting ORBIT...
echo.
start "" /B py side_notch.py >nul 2>&1
"%VENV_PY%" agent.py %*

if errorlevel 1 (
    echo.
    echo  [X] ORBIT exited with an error. Scroll up for the traceback.
    pause
    exit /b 1
)

echo.
echo  ORBIT session closed.
pause
endlocal

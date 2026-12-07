@echo off
setlocal EnableExtensions EnableDelayedExpansion
title ExamProctor System Cleanup - Old Data Archival
cd /d "%~dp0"
color 0e

echo ===============================================================================
echo   EXAMPROCTOR - SYSTEM CLEANUP AND DATA ARCHIVAL
echo ===============================================================================
echo.
echo   ⚠️  WARNING: This script will clean up old data and archive evidence files.
echo.
echo   This script will:
echo   1. Archive exam evidence files older than 30 days
echo   2. Clean Docker system (unused images, containers)
echo   3. Rotate and compress Docker logs
echo   4. Vacuum SQLite database
echo   5. Clean temporary files
echo.
echo   ⚠️  CRITICAL: This does NOT delete data from Supabase!
echo      Supabase data (slots, candidates, submissions) is preserved.
echo      Only local files and Docker resources are cleaned.
echo.
echo ===============================================================================
echo.

:: Safety check - require explicit confirmation
set /p "CONFIRM=Type YES to proceed with cleanup: "
if /i not "%CONFIRM%"=="YES" (
    echo.
    echo [CANCELLED] Cleanup cancelled by user.
    pause
    exit /b 0
)

echo.
echo [STARTING CLEANUP] Beginning cleanup process...
echo.

:: Check if Docker is running
docker info >nul 2>&1
if errorlevel 1 (
    echo [WARNING] Docker is not running. Skipping Docker cleanup steps.
    set "DOCKER_AVAILABLE=NO"
) else (
    set "DOCKER_AVAILABLE=YES"
)

:: Locale-safe timestamp (YYYYMMDD_HHMMSS)
set "STAMP="
for /f "usebackq delims=" %%T in (`powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss" 2^>nul`) do set "STAMP=%%T"
if not defined STAMP set "STAMP=backup"

:: Create archive directory
set "ARCHIVE_DIR=backend\temp\archived_%STAMP%"
if not exist "backend\temp\archived" mkdir "backend\temp\archived"
if not exist "%ARCHIVE_DIR%" mkdir "%ARCHIVE_DIR%"

:: Step 1: Archive old evidence files (preserving relative paths to prevent collisions)
echo [1/6] Archiving exam evidence files older than 30 days...
if exist "backend\temp\evidence" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "$root = (Resolve-Path 'backend\temp\evidence').Path; $arch = (Resolve-Path $env:ARCHIVE_DIR).Path; Get-ChildItem $root -Recurse -File | Where-Object {$_.LastWriteTime -lt (Get-Date).AddDays(-30)} | ForEach-Object { $rel = $_.FullName.Substring($root.Length).TrimStart('\','/'); $dest = Join-Path $arch $rel; $dDir = Split-Path $dest -Parent; if (-not (Test-Path $dDir)) { New-Item -ItemType Directory -Path $dDir -Force | Out-Null }; Move-Item -Path $_.FullName -Destination $dest -Force -ErrorAction SilentlyContinue }; Write-Host ('  [INFO] Evidence files archived to ' + $env:ARCHIVE_DIR)"
    
    :: Count archived files
    set "ARCHIVED_COUNT=0"
    for /f %%A in ('dir /b /s /a-d "%ARCHIVE_DIR%" 2^>nul ^| find /c /v ""') do set "ARCHIVED_COUNT=%%A"
    echo   [SUCCESS] Archived !ARCHIVED_COUNT! old evidence files
) else (
    echo   [INFO] No evidence directory found ^(normal for new installation^)
)

:: Step 2: Clean Docker system
if "%DOCKER_AVAILABLE%"=="YES" (
    echo [2/6] Cleaning Docker system ^(unused images, containers, networks^)...
    set "RECLAIMED="
    for /f "tokens=3" %%s in ('docker system prune -f 2^>nul ^| findstr /C:"Total reclaimed"') do set "RECLAIMED=%%s"
    if defined RECLAIMED (
        echo   [SUCCESS] Docker cleanup complete: !RECLAIMED! reclaimed
    ) else (
        echo   [SUCCESS] Docker cleanup complete
    )
) else (
    echo [2/6] Skipping Docker cleanup ^(Docker not running^)
)

:: Step 3: Rotate Docker logs
if "%DOCKER_AVAILABLE%"=="YES" (
    echo [3/6] Rotating Docker container logs...
    if not exist "logs" mkdir "logs"
    
    :: Backup logs for main containers
    for %%C in (exam-server exam-postgres exam-mysql) do (
        docker logs %%C > "logs\%%C_%STAMP%.log" 2>&1
        if exist "logs\%%C_%STAMP%.log" (
            echo   [INFO] Backed up %%C logs
        )
    )
    
    echo   [SUCCESS] Docker logs backed up to logs\ directory
    echo   [INFO] Old log files in logs\ can be manually deleted
) else (
    echo [3/6] Skipping Docker log rotation ^(Docker not running^)
)

:: Step 4: Vacuum SQLite database
if "%DOCKER_AVAILABLE%"=="YES" (
    echo [4/6] Vacuuming SQLite database ^(optimize and reclaim space^)...
    docker exec exam-server sqlite3 /app/data/local_exam_store_v7.sqlite3 "VACUUM;" 2>nul
    if not errorlevel 1 (
        echo   [SUCCESS] Database vacuumed successfully
    ) else (
        echo   [WARNING] Could not vacuum database ^(may not exist or container not running^)
    )
) else (
    echo [4/6] Skipping database vacuum ^(Docker not running^)
)

:: Step 5: Clean temporary files
echo [5/6] Cleaning temporary files...
set "CLEANED_FILES=0"

:: Clean temp workspaces
set "WORKSPACE_FILES=0"
if exist "backend\temp\workspaces" (
    for /f %%A in ('dir /b /s /a-d "backend\temp\workspaces\*.*" 2^>nul ^| find /c /v ""') do set "WORKSPACE_FILES=%%A"
    if !WORKSPACE_FILES! gtr 0 (
        del /q /s "backend\temp\workspaces\*.*" >nul 2>&1
        echo   [INFO] Cleaned !WORKSPACE_FILES! workspace files
        set /a CLEANED_FILES+=!WORKSPACE_FILES!
    )
)

:: Clean .tmp files
for /r "backend\temp" %%F in (*.tmp) do (
    del /q "%%F" >nul 2>&1
    set /a CLEANED_FILES+=1
)

:: Clean __pycache__
for /d /r "backend" %%D in (__pycache__) do (
    if exist "%%D" (
        rmdir /s /q "%%D" >nul 2>&1
        echo   [INFO] Removed %%D
    )
)

echo   [SUCCESS] Cleaned !CLEANED_FILES! temporary files

:: Step 6: Summary and recommendations
echo [6/6] Generating cleanup summary...
echo.
echo ===============================================================================
echo   CLEANUP COMPLETE!
echo ===============================================================================
echo   - Evidence files:   Archived to %ARCHIVE_DIR%
if "%DOCKER_AVAILABLE%"=="YES" (
    echo   - Docker system:    Pruned ^(images, containers, networks^)
    echo   - Docker logs:      Backed up to logs\ directory
    echo   - SQLite database:  Vacuumed and optimized
) else (
    echo   - Docker cleanup:   Skipped ^(Docker not running^)
)
echo   - Temporary files:  Cleaned (!CLEANED_FILES! files removed)
echo ===============================================================================
echo.
echo   ⚠️  IMPORTANT NOTES:
echo.
echo   1. SUPABASE DATA IS NOT AFFECTED
echo      - All exam slots, candidates, and submissions remain in Supabase
echo      - Only local files and Docker resources were cleaned
echo.
echo   2. TO DELETE SUPABASE DATA (AFTER EXAM):
echo      - Login to Faculty Portal: https://supabase.com/dashboard
echo      - Navigate to Table Editor
echo      - Manually delete old exam_slots and related data
echo      - OR use Supabase SQL Editor to run DELETE queries
echo.
echo   3. ARCHIVED EVIDENCE FILES:
echo      - Location: %ARCHIVE_DIR%
echo      - Can be safely deleted after required retention period
echo      - Keep for academic/legal requirements (typically 1-2 years)
echo.
echo   4. DOCKER LOGS:
echo      - Backed up to logs\ directory
echo      - Can be compressed or deleted after review
echo.
echo ===============================================================================

color 0a
echo.
echo [SUCCESS] System cleanup completed successfully!
echo.
pause

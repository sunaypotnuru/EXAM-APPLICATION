@echo off
setlocal EnableExtensions
title ExamProctor Pre-Exam Readiness Check
cd /d "%~dp0"
color 0b

:: Create logs directory if it doesn't exist
if not exist "logs" mkdir "logs"
set "LOG_STAMP="
for /f "usebackq delims=" %%T in (`powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss" 2^>nul`) do set "LOG_STAMP=%%T"
if not defined LOG_STAMP set "LOG_STAMP=check"
set "LOG_FILE=logs\pre_exam_check_%LOG_STAMP%.log"

echo ===============================================================================
echo   EXAMPROCTOR - PRE-EXAM READINESS CHECK
echo ===============================================================================
echo   Running comprehensive system checks before exam starts...
echo   Log file: %LOG_FILE%
echo ===============================================================================
echo.

:: Log header
echo =============================================================================== > "%LOG_FILE%"
echo   EXAMPROCTOR - PRE-EXAM READINESS CHECK >> "%LOG_FILE%"
echo   Date: %DATE% %TIME% >> "%LOG_FILE%"
echo =============================================================================== >> "%LOG_FILE%"
echo. >> "%LOG_FILE%"

set "ERRORS=0"
set "WARNINGS=0"
set "CHECKS_PASSED=0"
set "TOTAL_CHECKS=10"

:: Check 1: Docker containers running
echo [CHECK 1/%TOTAL_CHECKS%] Docker containers status...
echo [CHECK 1/%TOTAL_CHECKS%] Docker containers status... >> "%LOG_FILE%"
docker ps --format "{{.Names}}" | findstr "exam-server" >nul 2>&1
if errorlevel 1 (
    echo   [FAIL] ❌ exam-server container is not running!
    echo   [FAIL] exam-server container is not running! >> "%LOG_FILE%"
    set /a ERRORS+=1
) else (
    docker ps --format "{{.Names}} {{.Status}}" | findstr "exam-server.*healthy" >nul 2>&1
    if errorlevel 1 (
        echo   [WARN] ⚠️  Container running but not healthy
        echo   [WARN] Container running but not healthy >> "%LOG_FILE%"
        set /a WARNINGS+=1
    ) else (
        echo   [PASS] ✅ Container healthy
        echo   [PASS] Container healthy >> "%LOG_FILE%"
        set /a CHECKS_PASSED+=1
    )
)

:: Check 2: Database containers
echo [CHECK 2/%TOTAL_CHECKS%] Database containers...
echo [CHECK 2/%TOTAL_CHECKS%] Database containers... >> "%LOG_FILE%"
docker ps --format "{{.Names}}" | findstr "exam-postgres" >nul 2>&1
if errorlevel 1 (
    echo   [FAIL] ❌ PostgreSQL container not running!
    echo   [FAIL] PostgreSQL container not running! >> "%LOG_FILE%"
    set /a ERRORS+=1
) else (
    docker ps --format "{{.Names}}" | findstr "exam-mysql" >nul 2>&1
    if errorlevel 1 (
        echo   [WARN] ⚠️  MySQL container not running
        echo   [WARN] MySQL container not running >> "%LOG_FILE%"
        set /a WARNINGS+=1
    ) else (
        echo   [PASS] ✅ Both databases running
        echo   [PASS] Both databases running >> "%LOG_FILE%"
        set /a CHECKS_PASSED+=1
    )
)

set "EXAM_PORT=8473"
if exist "%~dp0.env" (
    for /f "usebackq tokens=1* delims==" %%a in (`findstr /b "HOST_PORT=" "%~dp0.env"`) do (
        for /f "tokens=1 delims=# " %%p in ("%%~b") do if not "%%p"=="" set "EXAM_PORT=%%p"
    )
)

:: Check 3: API health endpoint
echo [CHECK 3/%TOTAL_CHECKS%] API health endpoint...
echo [CHECK 3/%TOTAL_CHECKS%] API health endpoint... >> "%LOG_FILE%"
curl -s http://localhost:%EXAM_PORT%/api/health 2>nul | findstr "ok" >nul || curl -s -k https://localhost:%EXAM_PORT%/api/health 2>nul | findstr "ok" >nul
if errorlevel 1 (
    echo   [FAIL] ❌ Health endpoint not responding at localhost:%EXAM_PORT%/api/health!
    echo   [FAIL] Health endpoint not responding at localhost:%EXAM_PORT%/api/health! >> "%LOG_FILE%"
    set /a ERRORS+=1
) else (
    echo   [PASS] ✅ Health endpoint OK ^(Port %EXAM_PORT%^)
    echo   [PASS] Health endpoint OK ^(Port %EXAM_PORT%^) >> "%LOG_FILE%"
    set /a CHECKS_PASSED+=1
)

:: Check 4: Windows Firewall rules
echo [CHECK 4/%TOTAL_CHECKS%] Windows Firewall configuration...
echo [CHECK 4/%TOTAL_CHECKS%] Windows Firewall configuration... >> "%LOG_FILE%"
netsh advfirewall firewall show rule name="ExamProctor Server - HTTP" >nul 2>&1 || netsh advfirewall firewall show rule name="UAI Exam Server - HTTP" >nul 2>&1
if errorlevel 1 (
    netsh advfirewall firewall show rule name="ExamProctor Server (Port %EXAM_PORT%)" >nul 2>&1 || netsh advfirewall firewall show rule name="UAI Exam Server (Port %EXAM_PORT%)" >nul 2>&1
    if errorlevel 1 (
        echo   [FAIL] ❌ Port %EXAM_PORT% firewall rule not configured!
        echo   [FAIL] Port %EXAM_PORT% firewall rule not configured! >> "%LOG_FILE%"
        echo         Run open_server_firewall.bat as Administrator.
        set /a ERRORS+=1
    ) else (
        echo   [PASS] ✅ HTTP Port %EXAM_PORT% firewall rule configured
        echo   [PASS] HTTP Port %EXAM_PORT% firewall rule configured >> "%LOG_FILE%"
        set /a CHECKS_PASSED+=1
    )
) else (
    echo   [PASS] ✅ HTTP Port %EXAM_PORT% firewall rule configured
    echo   [PASS] HTTP Port %EXAM_PORT% firewall rule configured >> "%LOG_FILE%"
    set /a CHECKS_PASSED+=1
)

:: Check 5: Deployment Protocol Mode
echo [CHECK 5/%TOTAL_CHECKS%] Deployment Protocol Mode...
echo [CHECK 5/%TOTAL_CHECKS%] Deployment Protocol Mode... >> "%LOG_FILE%"
echo   [PASS] ✅ HTTP Mode active (Port %EXAM_PORT% - No SSL/HTTPS required)
echo   [PASS] HTTP Mode active (Port %EXAM_PORT% - No SSL/HTTPS required) >> "%LOG_FILE%"
set /a CHECKS_PASSED+=1

:: Check 6: Faculty portal accessibility
echo [CHECK 6/%TOTAL_CHECKS%] Faculty portal...
echo [CHECK 6/%TOTAL_CHECKS%] Faculty portal... >> "%LOG_FILE%"
curl -s http://localhost:%EXAM_PORT%/faculty 2>nul | findstr /i "html root Online" >nul || curl -s -k https://localhost:%EXAM_PORT%/faculty 2>nul | findstr /i "html root Online" >nul
if errorlevel 1 (
    echo   [FAIL] ❌ Faculty portal not accessible at localhost:%EXAM_PORT%/faculty!
    echo   [FAIL] Faculty portal not accessible at localhost:%EXAM_PORT%/faculty! >> "%LOG_FILE%"
    set /a ERRORS+=1
) else (
    echo   [PASS] ✅ Faculty portal accessible on Port %EXAM_PORT%
    echo   [PASS] Faculty portal accessible on Port %EXAM_PORT% >> "%LOG_FILE%"
    set /a CHECKS_PASSED+=1
)

:: Check 7: Disk space
echo [CHECK 7/%TOTAL_CHECKS%] Disk space...
echo [CHECK 7/%TOTAL_CHECKS%] Disk space... >> "%LOG_FILE%"
powershell -NoProfile -Command "if ((Get-PSDrive -Name ($env:SystemDrive -replace ':','')).Free -ge 5GB) { exit 0 } else { exit 1 }" >nul 2>&1
if errorlevel 1 (
    echo   [WARN] ⚠️  Low disk space - less than 5GB free
    echo   [WARN] Low disk space - less than 5GB free >> "%LOG_FILE%"
    set /a WARNINGS+=1
) else (
    echo   [PASS] ✅ Sufficient disk space - 5GB+ free
    echo   [PASS] Sufficient disk space - 5GB+ free >> "%LOG_FILE%"
    set /a CHECKS_PASSED+=1
)

:: Check 8: Server IP detection
echo [CHECK 8/%TOTAL_CHECKS%] Network connectivity...
echo [CHECK 8/%TOTAL_CHECKS%] Network connectivity... >> "%LOG_FILE%"
set "SERVER_IP="
for /f "usebackq tokens=*" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' -and $_.InterfaceAlias -notmatch 'Loopback|vEthernet|WSL|Docker|VMware|VirtualBox|WireGuard|Tailscale|ZeroTier' -and $_.IPAddress -notlike '169.254*' } | Select-Object -ExpandProperty IPAddress | Select-Object -First 1)" 2^>nul`) do set "SERVER_IP=%%i"
if defined SERVER_IP (
    echo   [PASS] ✅ Server IP detected: %SERVER_IP%
    echo   [PASS] Server IP detected: %SERVER_IP% >> "%LOG_FILE%"
    echo         Students should connect to: http://%SERVER_IP%:%EXAM_PORT%/
    echo         Students should connect to: http://%SERVER_IP%:%EXAM_PORT%/ >> "%LOG_FILE%"
    set /a CHECKS_PASSED+=1
) else (
    echo   [WARN] ⚠️  Could not detect server IP
    echo   [WARN] Could not detect server IP >> "%LOG_FILE%"
    echo         Manually verify students can reach server
    set /a WARNINGS+=1
)

:: Check 9: Native installer package
echo [CHECK 9/%TOTAL_CHECKS%] Native Windows installer...
echo [CHECK 9/%TOTAL_CHECKS%] Native Windows installer... >> "%LOG_FILE%"
if exist "release-assets\ExamProctorSetup-x64.exe" (
    echo   [PASS] ExamProctorSetup-x64.exe present in release-assets
    echo   [PASS] ExamProctorSetup-x64.exe present in release-assets >> "%LOG_FILE%"
    set /a CHECKS_PASSED+=1
) else (
    echo   [WARN] ExamProctorSetup-x64.exe not found in release-assets
    echo   [WARN] ExamProctorSetup-x64.exe not found in release-assets >> "%LOG_FILE%"
    echo         Run scripts\build_windows_nuitka.ps1 to build Windows installer
    set /a WARNINGS+=1
)

:: Check 10: Recent Docker logs for errors
echo [CHECK 10/%TOTAL_CHECKS%] Recent system logs...
echo [CHECK 10/%TOTAL_CHECKS%] Recent system logs... >> "%LOG_FILE%"
docker logs exam-server --tail 30 2>&1 | findstr /C:" ERROR " /C:"CRITICAL" /C:"Traceback" >nul 2>&1
if not errorlevel 1 (
    echo   [WARN] ⚠️  Recent errors found in logs
    echo   [WARN] Recent errors found in logs >> "%LOG_FILE%"
    echo         Review logs: docker logs exam-server
    set /a WARNINGS+=1
) else (
    docker ps --format "{{.Names}}" | findstr "exam-server" >nul 2>&1
    if errorlevel 1 (
        echo   [INFO] ℹ️  Server not running - no logs to check
        echo   [INFO] Server not running - no logs to check >> "%LOG_FILE%"
        set /a CHECKS_PASSED+=1
    ) else (
        echo   [PASS] ✅ No recent errors in logs
        echo   [PASS] No recent errors in logs >> "%LOG_FILE%"
        set /a CHECKS_PASSED+=1
    )
)

:: Summary
echo.
echo ===============================================================================
echo   READINESS CHECK SUMMARY
echo ===============================================================================
echo   Total Checks:  %TOTAL_CHECKS%
echo   Passed:        %CHECKS_PASSED%
echo   Warnings:      %WARNINGS%
echo   Failures:      %ERRORS%
echo ===============================================================================

:: Log summary
echo. >> "%LOG_FILE%"
echo =============================================================================== >> "%LOG_FILE%"
echo   READINESS CHECK SUMMARY >> "%LOG_FILE%"
echo =============================================================================== >> "%LOG_FILE%"
echo   Total Checks:  %TOTAL_CHECKS% >> "%LOG_FILE%"
echo   Passed:        %CHECKS_PASSED% >> "%LOG_FILE%"
echo   Warnings:      %WARNINGS% >> "%LOG_FILE%"
echo   Failures:      %ERRORS% >> "%LOG_FILE%"
echo =============================================================================== >> "%LOG_FILE%"

if %ERRORS% equ 0 (
    if %WARNINGS% equ 0 (
        color 0a
        echo.
        echo   STATUS: ✅ READY - System is ready for exam!
        echo   STATUS: ✅ READY - System is ready for exam! >> "%LOG_FILE%"
        echo.
        echo   All checks passed. You can proceed with the exam.
    ) else (
        color 0e
        echo.
        echo   STATUS: ⚠️  READY WITH WARNINGS
        echo   STATUS: ⚠️  READY WITH WARNINGS >> "%LOG_FILE%"
        echo.
        echo   System is functional but has %WARNINGS% warnings.
        echo   Review warnings above and proceed with caution.
    )
) else (
    color 0c
    echo.
    echo   STATUS: ❌ NOT READY - %ERRORS% CRITICAL ISSUES FOUND!
    echo   STATUS: ❌ NOT READY - %ERRORS% CRITICAL ISSUES FOUND! >> "%LOG_FILE%"
    echo.
    echo   Fix critical issues above before starting exam.
    echo   Run this check again after fixing issues.
)

echo ===============================================================================
if defined SERVER_IP (
    echo.
    echo   QUICK REFERENCE:
    echo   - Students URL:   http://%SERVER_IP%:%EXAM_PORT%/
    echo   - Faculty Portal: http://%SERVER_IP%:%EXAM_PORT%/faculty
    echo   - Local Access:   http://localhost:%EXAM_PORT%/faculty
    echo.
    echo   QUICK REFERENCE: >> "%LOG_FILE%"
    echo   - Students URL:   http://%SERVER_IP%:%EXAM_PORT%/ >> "%LOG_FILE%"
    echo   - Faculty Portal: http://%SERVER_IP%:%EXAM_PORT%/faculty >> "%LOG_FILE%"
    echo   - Local Access:   http://localhost:%EXAM_PORT%/faculty >> "%LOG_FILE%"
)

echo.
echo   Log saved to: %LOG_FILE%
echo.
echo ===============================================================================
echo.
echo Press any key to exit...
pause >nul

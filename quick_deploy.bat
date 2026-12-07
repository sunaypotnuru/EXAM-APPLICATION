@echo off
setlocal EnableExtensions EnableDelayedExpansion
title ExamProctor Quick Deploy - HTTP Server Setup
cd /d "%~dp0"
color 0b

echo ===============================================================================
echo   EXAMPROCTOR - QUICK DEPLOY (HTTP)
echo ===============================================================================
echo   This script will:
echo   1. Verify Docker is running
echo   2. Auto-detect server IP address
echo   3. Configure Windows Firewall (if Admin)
echo   4. Deploy HTTP server
echo   5. Open admin portal
echo ===============================================================================
echo.

:: Check if Docker is running
docker info >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker Desktop is not running!
    echo         Please start Docker Desktop and try again.
    pause
    exit /b 1
)

:: Check if .env exists
if not exist ".env" (
    echo [ERROR] .env file not found!
    echo         Please create .env file from .env.example
    pause
    exit /b 1
)

echo [STEP 1/5] Detecting server IP address...
:: Get primary LAN IPv4 address (excluding Loopback, vEthernet, WSL, Docker)
set "IP="
for /f "usebackq tokens=*" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' -and $_.InterfaceAlias -notmatch 'Loopback|vEthernet|WSL|Docker|VMware|VirtualBox|WireGuard|Tailscale|ZeroTier' -and $_.IPAddress -notlike '169.254*' } | Select-Object -ExpandProperty IPAddress | Select-Object -First 1)" 2^>nul`) do set "IP=%%i"
if not defined IP (
    for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4 Address" ^| findstr /v "127.0.0.1"') do (
        set "IP=%%a"
        set "IP=!IP: =!"
        goto :ip_found
    )
)
:ip_found

if not defined IP (
    echo [WARNING] Could not detect IP address. Using localhost.
    set "IP=127.0.0.1"
) else (
    echo [SUCCESS] Detected server IP: %IP%
)

set "EXAM_PORT=8473"
if exist "%~dp0.env" (
    for /f "usebackq tokens=1* delims==" %%a in (`findstr /b "HOST_PORT=" "%~dp0.env"`) do (
        for /f "tokens=1 delims=# " %%p in ("%%~b") do if not "%%p"=="" set "EXAM_PORT=%%p"
    )
)
powershell -NoProfile -Command "if ($env:EXAM_PORT -match '^\d+$' -and [int]$env:EXAM_PORT -ge 1 -and [int]$env:EXAM_PORT -le 65535) { exit 0 } else { exit 1 }" >nul 2>&1
if %errorLevel% neq 0 set "EXAM_PORT=8473"

echo.
echo [STEP 2/5] Configuring Windows Firewall...
:: Check if running as admin
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo [WARNING] Not running as Administrator. Skipping firewall configuration.
    echo           You may need to manually allow port %EXAM_PORT% through Windows Firewall.
    goto :skip_firewall
)

echo [FIREWALL] Administrator privileges detected. Configuring firewall...
:: Delete old rules
netsh advfirewall firewall delete rule name="UAI Exam Server - HTTP" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam Server" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam HTTPS" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam HTTP Redirect" >nul 2>&1
netsh advfirewall firewall delete rule name="ExamProctor Server - HTTP" >nul 2>&1

:: Add HTTP rule
netsh advfirewall firewall add rule name="ExamProctor Server - HTTP" dir=in action=allow protocol=TCP localport=%EXAM_PORT% >nul 2>&1
if %errorLevel% equ 0 (
    echo [FIREWALL] Port %EXAM_PORT% opened successfully
) else (
    echo [WARNING] Failed to open port %EXAM_PORT%. Firewall may block student connections.
)

:skip_firewall

echo.
echo [STEP 3/5] Checking Docker Compose...
docker compose version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker Compose not available!
    pause
    exit /b 1
)
echo [SUCCESS] Docker Compose available

echo.
echo [STEP 4/5] Building and deploying HTTP stack...
echo            This may take 1-2 minutes...
docker compose -f docker-compose.yml up -d --remove-orphans
if errorlevel 1 (
    echo.
    echo [ERROR] Docker Compose deployment failed
    echo         Check Docker Desktop and try again.
    pause
    exit /b 1
)

echo.
echo [STEP 5/5] Waiting for server to be healthy...
:wait_loop
set /a WAIT_COUNT=0
:wait_check
if %WAIT_COUNT% geq 60 goto :timeout
docker ps --filter "name=exam-server" --filter "health=healthy" --format "{{.Names}}" | findstr "exam-server" >nul 2>&1
if errorlevel 1 (
    set /a WAIT_COUNT+=1
    timeout /t 1 /nobreak >nul
    goto :wait_check
)
echo [SUCCESS] Server is healthy!

:: Get admin credentials from .env cleanly (preserve '!' and '=' characters inside password)
setlocal DisableDelayedExpansion
set "ADMIN_EMAIL="
set "ADMIN_PASSWORD="
for /f "tokens=1* delims==" %%a in ('findstr /b "SUPER_ADMIN_EMAIL=" .env') do set "ADMIN_EMAIL=%%b"
for /f "tokens=1* delims==" %%a in ('findstr /b "SUPER_ADMIN_PASSWORD=" .env') do set "ADMIN_PASSWORD=%%b"

echo.
echo ===============================================================================
echo   DEPLOYMENT COMPLETE!
echo ===============================================================================
echo.
docker ps --filter "name=exam-" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
echo.
echo ===============================================================================
echo   Student Portal: http://localhost:%EXAM_PORT%/
echo   Faculty Portal: http://localhost:%EXAM_PORT%/faculty
echo   Network Access: http://%IP%:%EXAM_PORT%/
echo.
echo   Admin Credentials:
powershell -NoProfile -Command "Write-Host ('  Email:    ' + $env:ADMIN_EMAIL); Write-Host ('  Password: ' + $env:ADMIN_PASSWORD)"
echo ===============================================================================
echo   All systems operational! Faculty portal opened in browser.
echo   Next Steps:
echo   1. Login with credentials above
echo   2. Create exam slot in faculty portal
echo   3. Students access: http://%IP%:%EXAM_PORT%/
echo ===============================================================================
echo.
endlocal

:: Open browser
start http://localhost:%EXAM_PORT%/faculty

pause
exit /b 0

:timeout
echo [WARNING] Server took longer than expected to start.
echo           Check Docker logs: docker logs exam-server
pause
exit /b 1

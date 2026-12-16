@echo off
:: =============================================================================
:: ExamProctor - Open Server Firewall (Run on Admin/Server Laptop)
:: =============================================================================
:: This allows student laptops to connect to your exam server
:: =============================================================================

title ExamProctor - Open Server Firewall
color 0b

echo ===============================================================================
echo   EXAMPROCTOR - OPEN SERVER FIREWALL
echo ===============================================================================
echo.
echo This will allow student laptops to connect to your exam server.
echo.

:: Check for Administrator privileges
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo [ERROR] Administrator privileges required!
    echo.
    echo Right-click this file and select "Run as Administrator"
    echo.
    pause
    exit /b 1
)

echo [FIREWALL] Configuring Windows Firewall to allow incoming connections...
echo.

:: Delete any obsolete rules (including legacy HTTPS / redirect rules)
netsh advfirewall firewall delete rule name="UAI Exam HTTPS" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam - HTTPS" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam Server - HTTPS" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam HTTP Redirect" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam - HTTPS Redirect" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam Server (Port 8000)" >nul 2>&1
netsh advfirewall firewall delete rule name="UAI Exam Server - HTTP" >nul 2>&1
netsh advfirewall firewall delete rule name="ExamProctor Server - HTTP" >nul 2>&1

set "EXAM_PORT=8473"
if exist "%~dp0.env" (
    for /f "usebackq tokens=1* delims==" %%a in (`findstr /b "HOST_PORT=" "%~dp0.env"`) do (
        for /f "tokens=1 delims=# " %%p in ("%%~b") do if not "%%p"=="" set "EXAM_PORT=%%p"
    )
)
powershell -NoProfile -Command "if ($env:EXAM_PORT -match '^\d+$' -and [int]$env:EXAM_PORT -ge 1 -and [int]$env:EXAM_PORT -le 65535) { exit 0 } else { exit 1 }" >nul 2>&1
if %errorLevel% neq 0 set "EXAM_PORT=8473"

:: Allow inbound TCP port %EXAM_PORT% (HTTP exam server)
netsh advfirewall firewall add rule name="ExamProctor Server - HTTP" dir=in action=allow protocol=TCP localport=%EXAM_PORT% profile=any >nul 2>&1
if %errorLevel% equ 0 (
    echo [SUCCESS] Port %EXAM_PORT% ^(HTTP^) - Incoming connections allowed
) else (
    echo [WARNING] Failed to configure port %EXAM_PORT% rule
)

:: Free port 80 from IIS (W3SVC) if running and forward TCP 80 -> %EXAM_PORT% so :8473 is hidden
powershell -NoProfile -Command "Stop-Service W3SVC, WAS -Force -ErrorAction SilentlyContinue; if (Get-Service W3SVC -ErrorAction SilentlyContinue) { Set-Service W3SVC -StartupType Disabled -ErrorAction SilentlyContinue }" >nul 2>&1
netsh advfirewall firewall delete rule name="ExamProctor Server - HTTP 80" >nul 2>&1
netsh advfirewall firewall add rule name="ExamProctor Server - HTTP 80" dir=in action=allow protocol=TCP localport=80 profile=any >nul 2>&1
netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=80 >nul 2>&1
netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=80 connectaddress=127.0.0.1 connectport=%EXAM_PORT% >nul 2>&1
if %errorLevel% equ 0 (
    echo [SUCCESS] Port 80 -^> %EXAM_PORT% forwarding ^& firewall enabled ^(port hidden URLs active^)
) else (
    echo [WARNING] Failed to configure port 80 forwarding rule
)

:: Allow Docker backend through firewall
netsh advfirewall firewall delete rule name="UAI Exam - Docker Backend" >nul 2>&1
netsh advfirewall firewall delete rule name="ExamProctor - Docker Backend" >nul 2>&1
netsh advfirewall firewall add rule name="ExamProctor - Docker Backend" dir=in action=allow program="C:\Program Files\Docker\Docker\resources\com.docker.backend.exe" >nul 2>&1
if %errorLevel% equ 0 (
    echo [SUCCESS] Docker backend - Allowed through firewall
) else (
    echo [WARNING] Docker backend rule failed ^(might not be needed^)
)

:: Allow Python (if running outside Docker)
netsh advfirewall firewall delete rule name="UAI Exam - Python" >nul 2>&1
netsh advfirewall firewall delete rule name="ExamProctor - Python" >nul 2>&1
for /f "usebackq delims=" %%P in (`where python 2^>nul`) do (
    netsh advfirewall firewall add rule name="ExamProctor - Python" dir=in action=allow program="%%P" >nul 2>&1
    goto :py_fw_done
)
:py_fw_done

:: Detect server LAN IP
set "SERVER_IP="
for /f "usebackq tokens=*" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' -and $_.InterfaceAlias -notmatch 'Loopback|vEthernet|WSL|Docker|VMware|VirtualBox|WireGuard|Tailscale|ZeroTier' -and $_.IPAddress -notlike '169.254*' } | Select-Object -ExpandProperty IPAddress | Select-Object -First 1)" 2^>nul`) do set "SERVER_IP=%%i"
if not defined SERVER_IP set "SERVER_IP=localhost"

echo.
echo ===============================================================================
echo [SUCCESS] Server firewall configured!
echo ===============================================================================
echo.
echo Students connect to: http://%SERVER_IP%/  ^(or http://%SERVER_IP%:%EXAM_PORT%/^)
echo Faculty portal:      http://%SERVER_IP%/faculty
echo Local access:        http://localhost/  ^(or http://localhost:%EXAM_PORT%/^)
echo.
echo NEXT STEPS:
echo 1. Verify server is running: docker ps
echo 2. Test from student laptop: http://%SERVER_IP%:%EXAM_PORT%/
echo.

pause

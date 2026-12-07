@echo off
setlocal EnableExtensions DisableDelayedExpansion
title ExamProctor v1 - One-Click GPU Docker Setup
cd /d "%~dp0"
color 0b

:: =============================================================================
:: Self-elevate to Administrator (needed for winget install & Windows Firewall)
:: =============================================================================
net session >nul 2>&1
if %errorlevel% neq 0 (
    if /i not "%~1"=="--elevated" (
        echo Requesting Administrator privileges for Docker setup and Firewall configuration...
        powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -ArgumentList '--elevated' -Verb RunAs"
        exit /b
    )
    echo [ERROR] Administrator privileges are required. Right-click this file and select "Run as administrator".
    pause
    exit /b 1
)

echo ===============================================================================
echo   EXAMPROCTOR (v1) - ONE-CLICK GPU DOCKER SETUP
echo ===============================================================================
echo   This script will:
echo     1. Verify NVIDIA GPU and drivers (nvidia-smi)
echo     2. Check or install Docker Desktop via winget (+ WSL2 check)
echo     3. Launch Docker Desktop and wait until the engine is ready
echo     4. Interactively create .env (from .env.example) with strong secrets
echo     5. Open the exam server port in Windows Firewall
echo     6. Build and launch Docker Compose with GPU acceleration
echo ===============================================================================
echo.

:: -----------------------------------------------------------------------------
:: STEP 1: Verify NVIDIA GPU & Drivers
:: -----------------------------------------------------------------------------
echo [STEP 1/6] Checking NVIDIA GPU availability...
set "NVIDIA_SMI=nvidia-smi"
where nvidia-smi >nul 2>&1
if errorlevel 1 (
    if exist "%SystemRoot%\System32\nvidia-smi.exe" (
        set "NVIDIA_SMI=%SystemRoot%\System32\nvidia-smi.exe"
    ) else if exist "%ProgramFiles%\NVIDIA Corporation\NVSMI\nvidia-smi.exe" (
        set "NVIDIA_SMI=%ProgramFiles%\NVIDIA Corporation\NVSMI\nvidia-smi.exe"
    ) else (
        echo [ERROR] NVIDIA GPU drivers not detected ^(nvidia-smi not found^).
        echo         Install the latest NVIDIA Game Ready / Studio / Data Center driver from:
        echo         https://www.nvidia.com/Download/index.aspx
        echo         Then re-run SETUP_GPU_DOCKER.bat.
        pause
        exit /b 1
    )
)
"%NVIDIA_SMI%" --query-gpu=name,driver_version,memory.total --format=csv,noheader
if errorlevel 1 (
    echo [ERROR] nvidia-smi failed to query GPU. Ensure NVIDIA drivers are installed cleanly.
    pause
    exit /b 1
)
echo [OK] NVIDIA GPU verified.
echo.

:: -----------------------------------------------------------------------------
:: STEP 2: Check / Install Docker Desktop & WSL2 via winget
:: -----------------------------------------------------------------------------
echo [STEP 2/6] Checking Docker Desktop installation...
set "DOCKER_BIN=C:\Program Files\Docker\Docker\resources\bin"
if exist "%DOCKER_BIN%\docker.exe" set "PATH=%DOCKER_BIN%;%PATH%"

where docker >nul 2>&1
if errorlevel 1 (
    echo [INFO] Docker CLI not found. Checking WSL2 and winget...
    where winget >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] winget ^(App Installer^) is not available on this Windows machine.
        echo         Please install Docker Desktop manually from:
        echo         https://www.docker.com/products/docker-desktop/
        pause
        exit /b 1
    )

    wsl --status >nul 2>&1
    if errorlevel 1 (
        echo [INFO] Installing WSL2 prerequisite ^(wsl --install --no-distribution^)...
        wsl --install --no-distribution
        if errorlevel 1 (
            echo [WARNING] WSL2 setup may require a Windows restart before Docker Desktop can start.
        )
    )

    echo [INFO] Installing Docker Desktop via winget...
    winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo [ERROR] Docker Desktop installation via winget failed.
        echo         Install manually from https://www.docker.com/products/docker-desktop/
        pause
        exit /b 1
    )
    if exist "%DOCKER_BIN%\docker.exe" set "PATH=%DOCKER_BIN%;%PATH%"
)

where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] docker.exe still not on PATH after installation.
    echo         Reboot Windows if WSL2 was just installed, then re-run SETUP_GPU_DOCKER.bat.
    pause
    exit /b 1
)

where nvidia-ctk >nul 2>&1
if errorlevel 1 (
    where choco >nul 2>&1
    if not errorlevel 1 (
        echo [INFO] Installing optional nvidia-container-toolkit via Chocolatey...
        choco install -y nvidia-container-toolkit
    ) else (
        echo [INFO] Docker Desktop on WSL2 supports NVIDIA GPU passthrough natively via recent NVIDIA drivers.
    )
)
echo [OK] Docker CLI ready.
echo.

:: -----------------------------------------------------------------------------
:: STEP 3: Start Docker Desktop if engine is not running
:: -----------------------------------------------------------------------------
echo [STEP 3/6] Checking Docker Engine status...
docker info >nul 2>&1
if errorlevel 1 (
    set "DOCKER_APP=C:\Program Files\Docker\Docker\Docker Desktop.exe"
    if exist "%DOCKER_APP%" (
        echo [INFO] Launching Docker Desktop... Please wait while the Linux/WSL2 engine starts ^(up to 120s^).
        start "" "%DOCKER_APP%"
    ) else (
        echo [ERROR] Docker daemon is not running and Docker Desktop.exe was not found.
        pause
        exit /b 1
    )

    set /a DOCKER_WAIT=0
    :wait_docker
    if %DOCKER_WAIT% geq 120 (
        echo [ERROR] Docker Engine did not become ready within 120 seconds.
        echo         Check Docker Desktop UI ^(or reboot if WSL2 was just enabled^) and re-run this script.
        pause
        exit /b 1
    )
    docker info >nul 2>&1
    if errorlevel 1 (
        set /a DOCKER_WAIT+=2
        timeout /t 2 /nobreak >nul
        goto :wait_docker
    )
)

docker compose version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] docker compose plugin not available. Ensure Docker Desktop Compose V2 is enabled.
    pause
    exit /b 1
)
echo [OK] Docker Engine and Docker Compose are ready.
echo.

:: -----------------------------------------------------------------------------
:: STEP 4: Create .env interactively (if missing or user opts to reconfigure)
:: -----------------------------------------------------------------------------
echo [STEP 4/6] Configuring environment file ^(.env^)...
set "WRITE_ENV=1"
if exist ".env" (
    set "OVERWRITE_CHOICE="
    set /p "OVERWRITE_CHOICE=.env already exists. Keep existing .env? [Y/n]: "
    if /i not "%OVERWRITE_CHOICE%"=="n" if /i not "%OVERWRITE_CHOICE%"=="no" (
        set "WRITE_ENV=0"
        echo [OK] Keeping existing .env.
    )
)

if "%WRITE_ENV%"=="1" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
      "$ErrorActionPreference = 'Stop'; " ^
      "function New-Secret([int]$len = 32) { $chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-'; $bytes = New-Object byte[] $len; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes); -join ($bytes | ForEach-Object { $chars[$_ -band 63] }) }; " ^
      "$basePath = if (Test-Path '.env.example') { '.env.example' } else { '' }; " ^
      "$adminEmail = Read-Host 'Super Admin Email [admin@institution.edu]'; if ([string]::IsNullOrWhiteSpace($adminEmail)) { $adminEmail = 'admin@institution.edu' }; " ^
      "$adminPass = Read-Host 'Super Admin Password [press Enter to auto-generate strong password]'; if ([string]::IsNullOrWhiteSpace($adminPass)) { $adminPass = New-Secret 16; Write-Host ('[GENERATED] Admin Password: ' + $adminPass) -ForegroundColor Yellow }; " ^
      "$hostPort = Read-Host 'Server HTTP Port [8473]'; if ($hostPort -notmatch '^\d+$' -or [int]$hostPort -lt 1 -or [int]$hostPort -gt 65535) { $hostPort = '8473' }; " ^
      "Write-Host 'Database backend modes:'; Write-Host '  1) sqlite (standalone offline on this GPU server)'; Write-Host '  2) auto   (cloud Supabase + offline SQLite fallback)'; " ^
      "$dbChoice = Read-Host 'Select DB mode [1/2, default 1]'; $dbBackend = if ($dbChoice -eq '2') { 'auto' } else { 'sqlite' }; " ^
      "$supaUrl = ''; $supaRef = ''; $supaKey = ''; " ^
      "if ($dbBackend -eq 'auto') { " ^
      "  $supaUrl = Read-Host 'SUPABASE_URL (e.g. https://xyz.supabase.co)'; " ^
      "  if ($supaUrl -match 'https://([^.]+)\.supabase\.co') { $supaRef = $Matches[1] } else { $supaRef = Read-Host 'SUPABASE_PROJECT_REF' }; " ^
      "  $supaKey = Read-Host 'SUPABASE_SERVICE_ROLE_KEY'; " ^
      "}; " ^
      "$hmac = New-Secret 48; $appKey = New-Secret 64; $mysqlPw = New-Secret 24; $pgPw = New-Secret 24; " ^
      "$lines = if ($basePath) { Get-Content $basePath } else { @() }; " ^
      "$kv = @{ DB_BACKEND=$dbBackend; EXAM_HMAC_SECRET=$hmac; APP_SECRET_KEY=$appKey; SUPER_ADMIN_EMAIL=$adminEmail.Trim(); SUPER_ADMIN_PASSWORD=$adminPass; HOST_PORT=$hostPort; MYSQL_ROOT_PASSWORD=$mysqlPw; POSTGRES_PASSWORD=$pgPw; GPU_ENABLED='true'; GPU_MEMORY_LIMIT_MB='2048'; MAX_CONCURRENT_GPU_JOBS='3' }; " ^
      "if ($supaUrl) { $kv['SUPABASE_URL'] = $supaUrl.Trim() }; " ^
      "if ($supaRef) { $kv['SUPABASE_PROJECT_REF'] = $supaRef.Trim() }; " ^
      "if ($supaKey) { $kv['SUPABASE_SERVICE_ROLE_KEY'] = $supaKey.Trim() }; " ^
      "$seen = @{}; $out = New-Object System.Collections.Generic.List[string]; " ^
      "foreach ($line in $lines) { " ^
      "  $m = [regex]::Match($line, '^\s*#?\s*([A-Z0-9_]+)\s*='); " ^
      "  if ($m.Success -and $kv.ContainsKey($m.Groups[1].Value)) { " ^
      "    $k = $m.Groups[1].Value; if (-not $seen.ContainsKey($k)) { $out.Add($k + '=' + $kv[$k]); $seen[$k] = $true } " ^
      "  } else { $out.Add($line) } " ^
      "}; " ^
      "foreach ($k in $kv.Keys) { if (-not $seen.ContainsKey($k)) { $out.Add($k + '=' + $kv[$k]) } }; " ^
      "[System.IO.File]::WriteAllLines((Join-Path (Get-Location) '.env'), $out, (New-Object System.Text.UTF8Encoding($false))); " ^
      "Write-Host '[OK] .env created cleanly.' -ForegroundColor Green"
    if errorlevel 1 (
        echo [ERROR] Failed creating .env.
        pause
        exit /b 1
    )
)
echo.

:: -----------------------------------------------------------------------------
:: STEP 5: Configure Windows Firewall for incoming student connections
:: -----------------------------------------------------------------------------
set "EXAM_PORT=8473"
if exist ".env" (
    for /f "usebackq tokens=1* delims==" %%a in (`findstr /b "HOST_PORT=" ".env"`) do (
        for /f "tokens=1 delims=# " %%p in ("%%~b") do if not "%%p"=="" set "EXAM_PORT=%%p"
    )
)
powershell -NoProfile -Command "if ($env:EXAM_PORT -match '^\d+$' -and [int]$env:EXAM_PORT -ge 1 -and [int]$env:EXAM_PORT -le 65535) { exit 0 } else { exit 1 }" >nul 2>&1
if errorlevel 1 set "EXAM_PORT=8473"

echo [STEP 5/6] Configuring Windows Firewall on TCP port %EXAM_PORT%...
netsh advfirewall firewall delete rule name="UAI Exam Server - HTTP" >nul 2>&1
netsh advfirewall firewall delete rule name="ExamProctor Server - HTTP" >nul 2>&1
netsh advfirewall firewall add rule name="ExamProctor Server - HTTP" dir=in action=allow protocol=TCP localport=%EXAM_PORT% profile=any >nul 2>&1
if errorlevel 1 (
    echo [WARNING] Could not add firewall rule for port %EXAM_PORT%.
) else (
    echo [OK] Windows Firewall rule added for port %EXAM_PORT%.
)
netsh advfirewall firewall delete rule name="UAI Exam - Docker Backend" >nul 2>&1
netsh advfirewall firewall delete rule name="ExamProctor - Docker Backend" >nul 2>&1
netsh advfirewall firewall add rule name="ExamProctor - Docker Backend" dir=in action=allow program="C:\Program Files\Docker\Docker\resources\com.docker.backend.exe" >nul 2>&1
echo.

:: -----------------------------------------------------------------------------
:: STEP 6: Build and deploy Docker Compose with GPU override
:: -----------------------------------------------------------------------------
echo [STEP 6/6] Building and starting containers with GPU acceleration...
echo            Running: docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
if errorlevel 1 (
    echo.
    echo [ERROR] GPU Docker deployment failed!
    echo         Verify WSL2 + Docker Desktop GPU settings and NVIDIA drivers, or run:
    echo         docker compose logs
    pause
    exit /b 1
)

echo.
echo [INFO] Waiting for exam-server health check...
set /a HEALTH_WAIT=0
:wait_health
if %HEALTH_WAIT% geq 90 (
    echo [WARNING] Server health check timed out after 90s. Check: docker logs exam-server
    goto :after_health
)
docker ps --filter "name=exam-server" --filter "health=healthy" --format "{{.Names}}" | findstr "exam-server" >nul 2>&1
if errorlevel 1 (
    set /a HEALTH_WAIT+=2
    timeout /t 2 /nobreak >nul
    goto :wait_health
)
echo [OK] exam-server is healthy!

:after_health
echo.
echo [INFO] Verifying GPU visibility inside exam-server container...
docker exec exam-server nvidia-smi
if errorlevel 1 (
    echo [WARNING] Container started, but nvidia-smi inside container returned an error.
    echo           Ensure Docker Desktop GPU / WSL2 integration is enabled, NVIDIA drivers are up to date, and restart Docker Desktop.
) else (
    echo [OK] GPU passthrough confirmed via nvidia-smi!
    echo [INFO] Verifying PyTorch CUDA inside exam-server...
    docker exec exam-server python -c "import torch; print('PyTorch:', torch.__version__, 'CUDA available:', torch.cuda.is_available(), 'Device:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'N/A')"
)

set "LAN_IP="
for /f "usebackq tokens=*" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' -and $_.InterfaceAlias -notmatch 'Loopback|vEthernet|WSL|Docker|VMware|VirtualBox|WireGuard|Tailscale|ZeroTier' -and $_.IPAddress -notlike '169.254*' } | Select-Object -ExpandProperty IPAddress | Select-Object -First 1)" 2^>nul`) do set "LAN_IP=%%i"
if not defined LAN_IP set "LAN_IP=127.0.0.1"

echo.
echo ===============================================================================
echo   GPU DOCKER DEPLOYMENT COMPLETE!
echo ===============================================================================
echo   Local URL:     http://localhost:%EXAM_PORT%/
echo   Faculty URL:   http://localhost:%EXAM_PORT%/faculty
echo   Student LAN:   http://%LAN_IP%:%EXAM_PORT%/
echo ===============================================================================
echo.
start http://localhost:%EXAM_PORT%/faculty
pause
exit /b 0

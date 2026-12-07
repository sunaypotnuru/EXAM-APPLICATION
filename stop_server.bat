@echo off
setlocal EnableExtensions
title ExamProctor - Stop Docker Servers
cd /d "%~dp0"

echo ===============================================================================
echo   EXAMPROCTOR - STOPPING DOCKER CONTAINERS
echo ===============================================================================

set "COMPOSE_CMD=docker compose"
docker compose version >nul 2>&1
if errorlevel 1 (
    docker-compose version >nul 2>&1
    if not errorlevel 1 set "COMPOSE_CMD=docker-compose"
)

echo [1/2] Stopping container stack (exam-server, exam-mysql, exam-postgres, exam-caddy)...
if exist "docker-compose.https.yml" (
    %COMPOSE_CMD% -f docker-compose.yml -f docker-compose.https.yml down >nul 2>&1
)
%COMPOSE_CMD% down

echo [2/2] Ensuring all exam container processes are terminated...
docker rm -f exam-server exam-mysql exam-postgres exam-caddy uai-exam-server uai-exam-mysql uai-exam-postgres uai-exam-caddy >nul 2>&1

echo.
echo ===============================================================================
echo [DONE] All examination server containers have been stopped successfully.
echo        Hardware resources (RAM, CPU, GPU) have been fully released.
echo ===============================================================================
echo.
timeout /t 5 >nul

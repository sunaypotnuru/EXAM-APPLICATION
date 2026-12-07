@echo off
setlocal EnableExtensions EnableDelayedExpansion
title ExamProctor - Complete Database Reset
color 0c
cd /d "%~dp0"

echo ===============================================================================
echo     EXAMPROCTOR - COMPLETE DATABASE PURGE ^& RESET
echo ===============================================================================
echo.
echo   WARNING: This script will completely clear all exam data from the database!
echo.
echo   - All test exam slots will be permanently removed.
echo   - All test candidates, telemetry logs, and submissions will be removed.
echo   - All audit logs will be cleared.
echo   - All non-admin accounts will be removed.
echo.
set "ADMIN_HINT=Configured SUPER_ADMIN"
if exist ".env" (
    for /f "usebackq tokens=1* delims==" %%a in (`findstr /b "SUPER_ADMIN_EMAIL=" .env`) do if not "%%b"=="" set "ADMIN_HINT=%%b"
)
echo   [PRESERVED] Super Admin access (%ADMIN_HINT%) is RETAINED.
echo.
echo ===============================================================================
echo.

if /i not "%~1"=="--force" (
    set /p "CONFIRM=Type CONFIRM to proceed with database purge: "
    if /i not "!CONFIRM!"=="CONFIRM" (
        echo [CANCELLED] Database purge cancelled.
        pause
        exit /b 0
    )
)

echo.
echo [EXECUTING] Running database purge via Docker container...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$pyLines = @(" ^
    "'import sys'," ^
    "'sys.path.insert(0, \"/app/backend\")'," ^
    "'from database import repo'," ^
    "'admins = repo.select(\"faculty_users\", [(\"role\", \"eq\", \"SUPER_ADMIN\")])'," ^
    "'if not admins:'," ^
    "'    print(\"[ERROR] No SUPER_ADMIN user found! Aborting.\")'," ^
    "'    sys.exit(1)'," ^
    "'admin = admins[0]'," ^
    "'print(\"[1/4] Found admin:\", admin.get(\"email\"))'," ^
    "'for t in [\"final_submissions\", \"code_drafts\", \"code_snapshots\", \"security_telemetry\", \"broadcast_messages\", \"question_sets\", \"candidates\", \"exam_slots\", \"audit_log\", \"academic_subjects\"]:'," ^
    "'    try:'," ^
    "'        n = repo.delete(t, [(\"id\", \"neq\", \"_never_match_\")])'," ^
    "'        print(\"      Cleared\", t, \":\", n)'," ^
    "'    except Exception as e:'," ^
    "'        print(\"      Note on\", t, \":\", e)'," ^
    "'try:'," ^
    "'    for r in repo.select(\"academic_students\"):'," ^
    "'        if r.get(\"roll_number\") is not None:'," ^
    "'            repo.delete(\"academic_students\", {\"roll_number\": r[\"roll_number\"]})'," ^
    "'except Exception as e:'," ^
    "'    print(\"      Note on academic_students:\", e)'," ^
    "'try:'," ^
    "'    n = repo.delete(\"faculty_users\", [(\"role\", \"neq\", \"SUPER_ADMIN\")])'," ^
    "'    print(\"      Cleared non-admin faculty:\", n)'," ^
    "'except Exception as e:'," ^
    "'    print(\"      Note on faculty_users:\", e)'," ^
    "'admins_after = repo.select(\"faculty_users\", [(\"role\", \"eq\", \"SUPER_ADMIN\")])'," ^
    "'if not admins_after:'," ^
    "'    repo.insert(\"faculty_users\", [admin])'," ^
    "'print(\"[SUCCESS] Database completely cleared! Preserved SUPER_ADMIN:\", admin.get(\"email\"))'" ^
    "); $py = ($pyLines -join \"`n\"); $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($py)); docker exec -e PYTHONPATH=/app/backend exam-server python3 -c \"import base64; exec(base64.b64decode('$b64').decode())\""

echo.
if /i not "%~1"=="--force" pause
endlocal

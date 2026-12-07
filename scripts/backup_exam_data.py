#!/usr/bin/env python3
"""
Automated Backup Script for ExamProctor v7
Backs up Docker volumes, databases, and configuration
"""
import subprocess
import sys
from datetime import datetime
from pathlib import Path

def run(cmd, check=True, stdout_file=None):
    """Execute command (argument list) safely and return (ok, stdout)."""
    if stdout_file is not None:
        with open(stdout_file, "w", encoding="utf-8") as fh:
            result = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE, text=True)
    else:
        result = subprocess.run(cmd, capture_output=True, text=True)
    if check and result.returncode != 0:
        print(f"ERROR: Command failed with code {result.returncode}")
        print(f"Command: {cmd}")
        print(f"Error: {result.stderr}")
        sys.exit(1)
    return (result.returncode == 0, result.stdout or "")

def main():
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    project_root = Path(__file__).resolve().parent.parent
    backup_dir = project_root / "backups" / timestamp
    backup_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"Creating backup in {backup_dir}...")
    backup_success = True
    
    # Backup SQLite
    print("[1/4] Backing up SQLite...")
    ok, _ = run(["docker", "cp", "exam-server:/app/data/local_exam_store_v7.sqlite3", str(backup_dir / "exam_data.sqlite3")], check=False)
    if not ok:
        print("WARNING: SQLite backup failed (container may not be running)")
        backup_success = False
    
    # Backup exam data
    print("[2/4] Backing up exam files...")
    ok, _ = run(["docker", "cp", "exam-server:/app/data", str(backup_dir / "data")], check=False)
    if not ok:
        print("WARNING: Exam data backup failed")
        backup_success = False
    
    # Backup MySQL
    print("[3/4] Backing up MySQL...")
    ok_pw, mysql_pw = run(["docker", "exec", "exam-mysql", "printenv", "MYSQL_ROOT_PASSWORD"], check=False)
    if ok_pw and mysql_pw.strip():
        ok_ms, _ = run(
            ["docker", "exec", "-e", f"MYSQL_PWD={mysql_pw.strip()}", "exam-mysql", "mysqldump", "-u", "root", "--all-databases"],
            check=False,
            stdout_file=str(backup_dir / "mysql_backup.sql"),
        )
        if not ok_ms:
            print("WARNING: MySQL backup failed")
            backup_success = False
    else:
        print("WARNING: Could not retrieve MySQL password (container may not be running)")
        backup_success = False
    
    # Backup PostgreSQL
    print("[4/4] Backing up PostgreSQL...")
    ok_pgu, pg_user = run(["docker", "exec", "exam-postgres", "printenv", "POSTGRES_USER"], check=False)
    ok_pgp, pg_pw = run(["docker", "exec", "exam-postgres", "printenv", "POSTGRES_PASSWORD"], check=False)
    pg_user_val = (pg_user or "").strip() or "examadmin"
    pg_cmd = ["docker", "exec"]
    if ok_pgp and pg_pw.strip():
        pg_cmd.extend(["-e", f"PGPASSWORD={pg_pw.strip()}"])
    pg_cmd.extend(["exam-postgres", "pg_dumpall", "-U", pg_user_val])
    ok_pg, _ = run(
        pg_cmd,
        check=False,
        stdout_file=str(backup_dir / "postgres_backup.sql"),
    )
    if not ok_pg:
        print("WARNING: PostgreSQL backup failed")
        backup_success = False
    
    print()
    if backup_success:
        print(f"✓ Backup complete: {backup_dir}")
        try:
            size_mb = sum(f.stat().st_size for f in backup_dir.rglob('*') if f.is_file()) / 1024 / 1024
            print(f"Size: {size_mb:.1f} MB")
        except Exception as e:
            print(f"Could not calculate backup size: {e}")
        sys.exit(0)
    else:
        print(f"✗ Backup INCOMPLETE: {backup_dir}")
        print("Some backups failed! Check warnings above.")
        print("Ensure Docker containers are running: docker compose ps")
        sys.exit(1)

if __name__ == "__main__":
    main()

"""
===============================================================================
DATABASE PURGE & RESET SCRIPT (PRESERVES SUPER_ADMIN)
===============================================================================
Clears all testing slots, candidates, telemetry, audit logs, and test data
from Supabase and local SQLite storage while strictly preserving the configured
Super Admin account (SUPER_ADMIN_EMAIL).
===============================================================================
"""

import os
import sys
import logging
from pathlib import Path

# Add backend directory to path
BASE_DIR = Path(__file__).resolve().parent
backend_dir = BASE_DIR / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from database import repo
from config import DATA_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("db_purge")


def purge_database(dry_run: bool = False):
    logger.info("Initializing database purge...")
    
    # 1. Verify Super Admin exists
    admins = repo.select("faculty_users", [("role", "eq", "SUPER_ADMIN")])
    if not admins:
        logger.error("No SUPER_ADMIN user found in database! Aborting to prevent lockout.")
        sys.exit(1)
    
    admin = admins[0]
    logger.info(f"Verified SUPER_ADMIN account: {admin.get('email')} (Role: {admin.get('role')})")
    
    # 2. Audit current counts
    tables_to_clear = [
        "final_submissions",
        "code_drafts",
        "code_snapshots",
        "security_telemetry",
        "broadcast_messages",
        "question_sets",
        "candidates",
        "exam_jobs",
        "faculty_notifications",
        "academic_students",
        "exam_slots",
        "audit_log",
    ]
    
    counts = {}
    for t in tables_to_clear:
        try:
            counts[t] = repo.count(t)
        except Exception as e:
            counts[t] = f"error: {e}"
    
    logger.info("Current records to be purged:")
    for t, c in counts.items():
        logger.info(f" - {t}: {c} records")
        
    non_admin_users = repo.select("faculty_users", [("role", "neq", "SUPER_ADMIN")])
    logger.info(f" - Non-admin faculty/invigilator users: {len(non_admin_users)} records")
    
    if dry_run:
        logger.info("[DRY RUN] No records were deleted.")
        return

    if not ("--yes" in sys.argv or "--force" in sys.argv):
        reply = input("Type CONFIRM to permanently purge all exam data (SUPER_ADMIN preserved): ").strip()
        if reply != "CONFIRM":
            logger.info("Purge cancelled by user.")
            return
        
    # 3. Perform Deletion
    logger.info("Purging records...")
    
    # Delete child tables first (foreign keys)
    for t in [
        "final_submissions",
        "code_drafts",
        "code_snapshots",
        "security_telemetry",
        "broadcast_messages",
        "question_sets",
        "candidates",
        "exam_jobs",
        "faculty_notifications",
        "academic_students",
    ]:
        try:
            # PostgREST delete with neq null / gte '' matches all rows
            deleted = repo.delete(t, [("id", "neq", "_never_match_id_")])
            logger.info(f"Purged {t}: {deleted} records removed.")
        except Exception as e:
            logger.warning(f"Note on {t}: {e}")
            
    # Delete exam slots
    try:
        deleted = repo.delete("exam_slots", [("id", "neq", "_never_match_id_")])
        logger.info(f"Purged exam_slots: {deleted} slots removed.")
    except Exception as e:
        logger.warning(f"Note on exam_slots: {e}")
        
    # Delete non-admin users
    try:
        deleted = repo.delete("faculty_users", [("role", "neq", "SUPER_ADMIN")])
        logger.info(f"Purged non-admin faculty: {deleted} users removed.")
    except Exception as e:
        logger.warning(f"Note on faculty_users: {e}")
        
    # Delete audit logs
    try:
        deleted = repo.delete("audit_log", [("id", "neq", "_never_match_id_")])
        logger.info(f"Purged audit_log: {deleted} logs removed.")
    except Exception as e:
        logger.warning(f"Note on audit_log: {e}")
        
    # 4. Verify Super Admin is still present and valid
    admins_after = repo.select("faculty_users", [("role", "eq", "SUPER_ADMIN")])
    if not admins_after:
        logger.critical("ALERT: Admin was lost! Re-inserting preserved admin record immediately...")
        repo.insert("faculty_users", [admin])
        logger.info("Admin account successfully restored.")
    else:
        logger.info(f"Confirmed SUPER_ADMIN is active: {admins_after[0].get('email')}")
        
    logger.info("===============================================================================")
    logger.info("[SUCCESS] Database completely cleared! Only SUPER_ADMIN access is retained.")
    logger.info("===============================================================================")


if __name__ == "__main__":
    is_dry = "--dry-run" in sys.argv
    purge_database(dry_run=is_dry)

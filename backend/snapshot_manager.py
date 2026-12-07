"""
Snapshot Management System
Handles webcam snapshot storage with automatic cleanup and first-image preservation
"""

import os
import re
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Dict, Optional
import logging

from config import DATA_DIR, SNAPSHOT_KEEP_LATEST

logger = logging.getLogger(__name__)

_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9._\-@]")
_WINDOWS_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})


class SnapshotManager:
    """
    Manages webcam snapshots with automatic cleanup.
    - Stores first snapshot permanently as {roll_number}.jpg
    - Keeps only the latest N snapshots for monitoring
    - Automatically deletes old snapshots to prevent database/storage bloat
    """

    def __init__(self):
        self.snapshots_dir = DATA_DIR / "snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._snap_locks = [threading.Lock() for _ in range(256)]
        if hasattr(os, "chmod") and os.name != "nt":
            try:
                os.chmod(self.snapshots_dir, 0o700)
            except OSError:
                pass

    @staticmethod
    def _sanitize_component(value: str, uppercase: bool = False) -> str:
        raw = str(value or "").strip()
        if not raw or ".." in raw or "/" in raw or "\\" in raw or "\x00" in raw:
            raise ValueError("Invalid snapshot identifier")
        if uppercase:
            raw = raw.upper()
        safe = _SAFE_ID_RE.sub("_", raw).strip(".")
        stem = safe.split(".", 1)[0].upper()
        if not safe or safe in (".", "..") or ".." in safe or stem in _WINDOWS_RESERVED_NAMES:
            raise ValueError("Invalid snapshot identifier")
        return safe[:100]

    def _lock_for(self, safe_slot: str, safe_roll: str) -> threading.Lock:
        idx = zlib.crc32(f"{safe_slot}\x00{safe_roll}".encode("utf-8")) % len(self._snap_locks)
        return self._snap_locks[idx]

    def _safe_slot_dir(self, slot_id: str) -> Path:
        base = self.snapshots_dir.resolve()
        safe_slot = self._sanitize_component(slot_id)
        slot_dir = (base / safe_slot).resolve()
        if not slot_dir.is_relative_to(base) or slot_dir == base:
            raise ValueError("Snapshot slot path escapes base directory")
        return slot_dir

    def get_snapshot_dir(
        self, slot_id: str, roll_number: str, create: bool = True
    ) -> Path:
        """Get the snapshot directory for a specific candidate"""
        base = self.snapshots_dir.resolve()
        safe_slot = self._sanitize_component(slot_id)
        safe_roll = self._sanitize_component(roll_number, uppercase=True)
        slot_dir = (base / safe_slot).resolve()
        candidate_dir = (slot_dir / safe_roll).resolve()
        if not candidate_dir.is_relative_to(base) or candidate_dir.parent == base:
            raise ValueError("Snapshot candidate path escapes base directory")
        if create:
            slot_dir.mkdir(parents=True, exist_ok=True)
            candidate_dir.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "chmod") and os.name != "nt":
                for d in (self.snapshots_dir, slot_dir, candidate_dir):
                    try:
                        os.chmod(d, 0o700)
                    except OSError:
                        pass
        return candidate_dir

    def get_first_snapshot_path(
        self, slot_id: str, roll_number: str, create: bool = True
    ) -> Path:
        """Get the path for the permanent first snapshot"""
        roll = self._sanitize_component(roll_number, uppercase=True)
        return self.get_snapshot_dir(slot_id, roll, create=create) / f"{roll}.jpg"

    def save_snapshot(
        self,
        slot_id: str,
        roll_number: str,
        image_data: bytes,
        timestamp: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Save a webcam snapshot with automatic cleanup.

        Args:
            slot_id: Exam slot ID
            roll_number: Student roll number
            image_data: Raw image bytes (JPEG format)
            timestamp: Optional timestamp (defaults to current time)

        Returns:
            Dictionary with save result and paths
        """
        safe_slot = self._sanitize_component(slot_id)
        roll = self._sanitize_component(roll_number, uppercase=True)
        candidate_dir = self.get_snapshot_dir(safe_slot, roll, create=True)

        # Generate millisecond timestamp if not provided to avoid 1-second collisions
        if timestamp is None:
            safe_ts = str(time.time_ns() // 1_000_000)
        else:
            safe_ts = self._sanitize_component(str(timestamp))

        # Paths
        first_snapshot = self.get_first_snapshot_path(safe_slot, roll)
        current_snapshot = (candidate_dir / f"snapshot_{safe_ts}.jpg").resolve()
        if not current_snapshot.is_relative_to(candidate_dir.resolve()):
            raise ValueError("Invalid snapshot filename")

        with self._lock_for(safe_slot, roll):
            # Check if first snapshot exists BEFORE saving
            first_existed_before = first_snapshot.exists()

            result = {
                "saved": False,
                "first_snapshot_exists": first_existed_before,
                "current_path": str(current_snapshot),
                "first_path": str(first_snapshot),
                "cleaned": 0,
            }

            tmp_cur = current_snapshot.with_suffix(".jpg.tmp")
            tmp_first = first_snapshot.with_suffix(".jpg.tmp")
            try:
                # Save current snapshot atomically
                tmp_cur.write_bytes(image_data)
                os.replace(tmp_cur, current_snapshot)
                if hasattr(os, "chmod") and os.name != "nt":
                    try:
                        os.chmod(current_snapshot, 0o600)
                    except OSError:
                        pass
                result["saved"] = True
                result["size_kb"] = len(image_data) // 1024

                # Save first snapshot if it doesn't exist
                if not first_existed_before:
                    tmp_first.write_bytes(image_data)
                    os.replace(tmp_first, first_snapshot)
                    if hasattr(os, "chmod") and os.name != "nt":
                        try:
                            os.chmod(first_snapshot, 0o600)
                        except OSError:
                            pass
                    result["first_snapshot_created"] = True
                    result["first_snapshot_exists"] = True  # Update flag after creation
                    logger.info(f"First snapshot saved for {roll} in slot {slot_id}")

                # Cleanup old snapshots (keep only latest N)
                result["cleaned"] = self._cleanup_old_snapshots(
                    candidate_dir, first_snapshot
                )

                return result

            except Exception as e:
                for tmp_f in (tmp_cur, tmp_first):
                    try:
                        tmp_f.unlink(missing_ok=True)
                    except OSError:
                        pass
                logger.error(f"Failed to save snapshot for {roll}: {e}")
                result["error"] = str(e)
                return result

    def _cleanup_old_snapshots(self, candidate_dir: Path, first_snapshot: Path) -> int:
        """
        Keep only the latest N snapshots, delete older ones.
        Never delete the first snapshot (permanent reference image).
        """
        try:
            # Get all snapshot files (excluding the permanent first snapshot)
            snapshots = []
            for file in candidate_dir.glob("snapshot_*.jpg"):
                if file != first_snapshot and not file.is_symlink():
                    snapshots.append((file.stat().st_mtime_ns, file.name, file))

            # Sort by modification time (newest first, deterministic tie-break on filename)
            snapshots.sort(key=lambda item: (item[0], item[1]), reverse=True)

            # Keep only the latest N snapshots
            keep_count = max(1, SNAPSHOT_KEEP_LATEST)  # At least keep 1
            to_delete = snapshots[keep_count:]

            # Delete old snapshots
            deleted = 0
            for _, _, file_path in to_delete:
                try:
                    file_path.unlink()
                    deleted += 1
                except Exception as e:
                    logger.warning(f"Failed to delete old snapshot {file_path}: {e}")

            if deleted > 0:
                logger.debug(
                    f"Cleaned up {deleted} old snapshots from {candidate_dir.name}"
                )
            return deleted

        except Exception as e:
            logger.error(f"Snapshot cleanup failed for {candidate_dir}: {e}")
            return 0

    def _get_cleanup_count(self, candidate_dir: Path) -> int:
        """Get count of current snapshot files (excluding first snapshot)"""
        try:
            count = 0
            for file in candidate_dir.glob("snapshot_*.jpg"):
                count += 1
            return count
        except Exception:
            return 0

    def get_latest_only_snapshot(self, slot_id: str, roll_number: str) -> Optional[bytes]:
        """Get the newest periodic/anomaly snapshot without falling back to the baseline first snapshot."""
        safe_slot = self._sanitize_component(slot_id)
        safe_roll = self._sanitize_component(roll_number, uppercase=True)
        with self._lock_for(safe_slot, safe_roll):
            candidate_dir = self.get_snapshot_dir(safe_slot, safe_roll, create=False)
            if not candidate_dir.is_dir():
                return None
            try:
                snapshots = [
                    (file.stat().st_mtime_ns, file.name, file)
                    for file in candidate_dir.glob("snapshot_*.jpg")
                    if not file.is_symlink()
                ]
                if not snapshots:
                    return None
                snapshots.sort(key=lambda item: (item[0], item[1]), reverse=True)
                return snapshots[0][2].read_bytes()
            except Exception as e:
                logger.error(f"Failed to get latest-only snapshot: {e}")
                return None

    def get_latest_snapshot(self, slot_id: str, roll_number: str) -> Optional[bytes]:
        """Get the most recent snapshot for a candidate"""
        safe_slot = self._sanitize_component(slot_id)
        safe_roll = self._sanitize_component(roll_number, uppercase=True)
        with self._lock_for(safe_slot, safe_roll):
            candidate_dir = self.get_snapshot_dir(
                safe_slot, safe_roll, create=False
            )
            if not candidate_dir.is_dir():
                return None

            try:
                # Get all snapshots (excluding first snapshot)
                snapshots = []
                for file in candidate_dir.glob("snapshot_*.jpg"):
                    if not file.is_symlink():
                        snapshots.append((file.stat().st_mtime_ns, file.name, file))

                if not snapshots:
                    # Return first snapshot if no current snapshots exist
                    first = self.get_first_snapshot_path(safe_slot, safe_roll, create=False)
                    if first.exists() and not first.is_symlink():
                        return first.read_bytes()
                    return None

                # Return newest snapshot
                snapshots.sort(key=lambda item: (item[0], item[1]), reverse=True)
                latest_file = snapshots[0][2]
                return latest_file.read_bytes()

            except Exception as e:
                logger.error(f"Failed to get latest snapshot: {e}")
                return None

    def get_first_snapshot(self, slot_id: str, roll_number: str) -> Optional[bytes]:
        """Get the permanent first snapshot for a candidate (for faculty display)"""
        safe_slot = self._sanitize_component(slot_id)
        safe_roll = self._sanitize_component(roll_number, uppercase=True)
        with self._lock_for(safe_slot, safe_roll):
            first_snapshot = self.get_first_snapshot_path(
                safe_slot, safe_roll, create=False
            )

            try:
                if first_snapshot.exists() and not first_snapshot.is_symlink():
                    return first_snapshot.read_bytes()
                return None
            except Exception as e:
                logger.error(f"Failed to get first snapshot: {e}")
                return None

    def get_snapshot_info(self, slot_id: str, roll_number: str) -> Dict[str, Any]:
        """Get information about snapshots for a candidate"""
        roll = self._sanitize_component(roll_number, uppercase=True)
        safe_slot = self._sanitize_component(slot_id)
        with self._lock_for(safe_slot, roll):
            candidate_dir = self.get_snapshot_dir(safe_slot, roll, create=False)
            first_snapshot = self.get_first_snapshot_path(safe_slot, roll, create=False)

            info = {
                "roll_number": roll,
                "slot_id": safe_slot,
                "first_snapshot_exists": first_snapshot.exists() and not first_snapshot.is_symlink(),
                "first_snapshot_path": (
                    str(first_snapshot)
                    if first_snapshot.exists() and not first_snapshot.is_symlink()
                    else None
                ),
                "current_snapshots": 0,
                "total_size_kb": 0,
            }

            if not candidate_dir.is_dir():
                return info

            try:
                # Count current snapshots
                snapshots = [s for s in candidate_dir.glob("snapshot_*.jpg") if not s.is_symlink()]
                info["current_snapshots"] = len(snapshots)

                # Calculate total size
                total_size = 0
                if first_snapshot.exists() and not first_snapshot.is_symlink():
                    total_size += first_snapshot.stat().st_size
                for snapshot in snapshots:
                    total_size += snapshot.stat().st_size

                info["total_size_kb"] = total_size // 1024
                info["latest_snapshot_time"] = (
                    max([s.stat().st_mtime for s in snapshots]) if snapshots else None
                )

            except Exception as e:
                info["error"] = str(e)

            return info

    def cleanup_slot_snapshots(self, slot_id: str):
        """Clean up all snapshots for a completed exam slot"""
        safe_slot = self._sanitize_component(slot_id)
        slot_dir = self._safe_slot_dir(safe_slot)

        if not slot_dir.exists():
            return {"cleaned": 0}

        try:
            deleted_candidates = 0
            deleted_files = 0
            total_size = 0

            # For each candidate in the slot
            for candidate_dir in list(slot_dir.iterdir()):
                if candidate_dir.is_dir() and not candidate_dir.is_symlink():
                    with self._lock_for(safe_slot, candidate_dir.name):
                        # Count and delete all snapshots and orphaned temp files for this candidate
                        for pattern in ("*.jpg", "*.tmp"):
                            for file in candidate_dir.glob(pattern):
                                if not file.is_symlink():
                                    total_size += file.stat().st_size
                                    deleted_files += 1
                                file.unlink(missing_ok=True)

                        # Remove candidate directory if empty
                        try:
                            candidate_dir.rmdir()
                            deleted_candidates += 1
                        except Exception:
                            pass  # Directory not empty, that's okay

            try:
                slot_dir.rmdir()
            except Exception:
                pass

            logger.info(
                f"Cleaned up {deleted_files} snapshots ({total_size // 1024} KB) for slot {slot_id}"
            )

            return {
                "cleaned": deleted_files,
                "candidates": deleted_candidates,
                "size_kb": total_size // 1024,
            }

        except Exception as e:
            logger.error(f"Failed to cleanup slot snapshots: {e}")
            return {"error": str(e)}


# Global snapshot manager instance
snapshot_manager = SnapshotManager()

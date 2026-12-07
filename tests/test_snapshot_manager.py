"""
Tests for Snapshot Management System
"""

import pytest
import tempfile
import shutil
from pathlib import Path
import time

# Add backend to path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from snapshot_manager import SnapshotManager
from config import DATA_DIR


@pytest.fixture
def temp_snapshot_manager():
    """Create a temporary snapshot manager for testing"""
    # Create temporary directory
    temp_dir = Path(tempfile.mkdtemp())

    # Create manager with temp directory
    manager = SnapshotManager()
    manager.snapshots_dir = temp_dir

    yield manager

    # Cleanup
    try:
        shutil.rmtree(temp_dir)
    except:
        pass


@pytest.fixture
def sample_image_data():
    """Create sample JPEG data for testing"""
    # Minimal valid JPEG header
    return (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        + b"\x00" * 1000
    )


class TestSnapshotManager:
    """Test snapshot management functionality"""

    def test_create_snapshot_directory(self, temp_snapshot_manager):
        """Test snapshot directory creation"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-001"
        roll = "TEST001"

        snapshot_dir = manager.get_snapshot_dir(slot_id, roll)

        assert snapshot_dir.exists()
        assert snapshot_dir.is_dir()
        assert slot_id in str(snapshot_dir)
        assert roll in str(snapshot_dir)

    def test_save_first_snapshot(self, temp_snapshot_manager, sample_image_data):
        """Test saving the first permanent snapshot"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-001"
        roll = "TEST001"

        result = manager.save_snapshot(slot_id, roll, sample_image_data)

        assert result["saved"] is True
        assert result["first_snapshot_created"] is True
        assert result["first_snapshot_exists"] is True

        # Verify first snapshot exists
        first_path = manager.get_first_snapshot_path(slot_id, roll)
        assert first_path.exists()
        assert first_path.read_bytes() == sample_image_data

    def test_save_multiple_snapshots_with_cleanup(
        self, temp_snapshot_manager, sample_image_data
    ):
        """Test saving multiple snapshots with automatic cleanup"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-002"
        roll = "TEST002"

        # Save first snapshot
        result1 = manager.save_snapshot(slot_id, roll, sample_image_data, "1000")
        assert result1["saved"] is True
        assert result1["first_snapshot_created"] is True

        # Save second snapshot (should keep both if SNAPSHOT_KEEP_LATEST >= 2)
        result2 = manager.save_snapshot(slot_id, roll, sample_image_data, "2000")
        assert result2["saved"] is True
        assert result2["first_snapshot_exists"] is True

        # Save third snapshot (should cleanup old ones based on SNAPSHOT_KEEP_LATEST)
        result3 = manager.save_snapshot(slot_id, roll, sample_image_data, "3000")
        assert result3["saved"] is True

        # Verify first snapshot still exists (never deleted)
        first_path = manager.get_first_snapshot_path(slot_id, roll)
        assert first_path.exists()

    def test_get_latest_snapshot(self, temp_snapshot_manager, sample_image_data):
        """Test retrieving the latest snapshot"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-003"
        roll = "TEST003"

        # Save multiple snapshots
        manager.save_snapshot(slot_id, roll, sample_image_data + b"1", "1000")
        time.sleep(0.01)  # Ensure different timestamps
        manager.save_snapshot(slot_id, roll, sample_image_data + b"2", "2000")
        time.sleep(0.01)
        latest_data = sample_image_data + b"3"
        manager.save_snapshot(slot_id, roll, latest_data, "3000")

        # Get latest snapshot
        retrieved = manager.get_latest_snapshot(slot_id, roll)
        assert retrieved is not None
        assert b"3" in retrieved  # Should be the latest one

    def test_get_first_snapshot(self, temp_snapshot_manager, sample_image_data):
        """Test retrieving the permanent first snapshot"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-004"
        roll = "TEST004"

        first_data = sample_image_data + b"FIRST"

        # Save first snapshot
        manager.save_snapshot(slot_id, roll, first_data, "1000")

        # Save more snapshots
        manager.save_snapshot(slot_id, roll, sample_image_data + b"2", "2000")
        manager.save_snapshot(slot_id, roll, sample_image_data + b"3", "3000")

        # Get first snapshot
        retrieved = manager.get_first_snapshot(slot_id, roll)
        assert retrieved is not None
        assert b"FIRST" in retrieved  # Should be the original first snapshot

    def test_snapshot_info(self, temp_snapshot_manager, sample_image_data):
        """Test getting snapshot information"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-005"
        roll = "TEST005"

        # Initially no snapshots
        info = manager.get_snapshot_info(slot_id, roll)
        assert info["first_snapshot_exists"] is False
        assert info["current_snapshots"] == 0

        # Save snapshots
        manager.save_snapshot(slot_id, roll, sample_image_data, "1000")
        manager.save_snapshot(slot_id, roll, sample_image_data, "2000")

        # Check info
        info = manager.get_snapshot_info(slot_id, roll)
        assert info["first_snapshot_exists"] is True
        assert info["current_snapshots"] >= 1  # Depends on cleanup policy
        assert info["total_size_kb"] > 0

    def test_cleanup_slot_snapshots(self, temp_snapshot_manager, sample_image_data):
        """Test cleaning up all snapshots for a slot"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-cleanup"

        # Save snapshots for multiple students
        for i in range(3):
            roll = f"TEST{i:03d}"
            manager.save_snapshot(slot_id, roll, sample_image_data, f"{i}000")
            manager.save_snapshot(slot_id, roll, sample_image_data, f"{i}001")

        # Cleanup slot
        result = manager.cleanup_slot_snapshots(slot_id)

        assert result["cleaned"] > 0
        assert result["candidates"] >= 0

        # Verify snapshots are gone
        info = manager.get_snapshot_info(slot_id, "TEST000")
        assert info["first_snapshot_exists"] is False

    def test_roll_number_normalization(self, temp_snapshot_manager, sample_image_data):
        """Test that roll numbers are normalized to uppercase"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-006"
        roll_lower = "test006"
        roll_upper = "TEST006"

        # Save with lowercase
        manager.save_snapshot(slot_id, roll_lower, sample_image_data)

        # Retrieve with uppercase
        retrieved = manager.get_first_snapshot(slot_id, roll_upper)
        assert retrieved is not None

        # Info should work with both
        info1 = manager.get_snapshot_info(slot_id, roll_lower)
        info2 = manager.get_snapshot_info(slot_id, roll_upper)
        assert info1["first_snapshot_exists"] == info2["first_snapshot_exists"]

    def test_snapshot_size_validation(self, temp_snapshot_manager):
        """Test that very small data is handled"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-007"
        roll = "TEST007"

        # Save valid data
        valid_data = b"\xff\xd8\xff\xe0" + b"\x00" * 200
        result = manager.save_snapshot(slot_id, roll, valid_data)
        assert result["saved"] is True
        assert result["size_kb"] >= 0

    def test_concurrent_snapshots_different_students(
        self, temp_snapshot_manager, sample_image_data
    ):
        """Test saving snapshots for different students simultaneously"""
        manager = temp_snapshot_manager

        slot_id = "test-slot-008"

        results = []
        for i in range(5):
            roll = f"TEST{i:03d}"
            result = manager.save_snapshot(
                slot_id, roll, sample_image_data + bytes([i])
            )
            results.append(result)

        # All should succeed
        assert all(r["saved"] for r in results)

        # Each student should have their first snapshot
        for i in range(5):
            roll = f"TEST{i:03d}"
            first = manager.get_first_snapshot(slot_id, roll)
            assert first is not None
            assert bytes([i]) in first

    def test_strict_retention_first_and_latest_only(
        self, temp_snapshot_manager, sample_image_data, monkeypatch
    ):
        """Verify that only the permanent first image and the latest live image are kept, older intermediate snapshots are deleted."""
        manager = temp_snapshot_manager
        monkeypatch.setattr("snapshot_manager.SNAPSHOT_KEEP_LATEST", 1)
        slot_id = "slot-strict-001"
        roll = "STUDENT99"

        # Save baseline + 4 periodic updates
        for t in ["1001", "1002", "1003", "1004", "1005"]:
            manager.save_snapshot(
                slot_id, roll, sample_image_data + t.encode(), timestamp=t
            )

        cand_dir = manager.get_snapshot_dir(slot_id, roll)
        all_files = sorted([f.name for f in cand_dir.glob("*.jpg")])

        # Exactly 2 files: STUDENT99.jpg (first) and snapshot_1005.jpg (latest)
        assert "STUDENT99.jpg" in all_files
        assert "snapshot_1005.jpg" in all_files
        assert len(all_files) == 2
        assert "snapshot_1001.jpg" not in all_files
        assert "snapshot_1002.jpg" not in all_files
        assert "snapshot_1003.jpg" not in all_files
        assert "snapshot_1004.jpg" not in all_files


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

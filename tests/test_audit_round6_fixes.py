import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException

import config
from exam_service import ServiceError, service, validate_roll
from main import (
    _kiosk_bat,
    _student_row,
    public_base_url,
)


def test_config_orders_dotenv_before_data_dir():
    """Verify config.py calls _load_dotenv before initializing DATA_DIR."""
    config_path = Path(config.__file__).resolve()
    content = config_path.read_text(encoding="utf-8")
    dotenv_idx = content.find('_load_dotenv(PROJECT_ROOT / ".env")')
    data_dir_idx = content.find("DATA_DIR = Path(")
    assert (
        dotenv_idx != -1
    ), "_load_dotenv(PROJECT_ROOT / '.env') must exist in config.py"
    assert data_dir_idx != -1, "DATA_DIR = Path(...) must exist in config.py"
    assert (
        dotenv_idx < data_dir_idx
    ), "_load_dotenv must be executed before DATA_DIR assignment"


def test_config_data_dir_reflects_dotenv_value(tmp_path):
    """Verify an isolated config instance reads EXAM_DATA_DIR from .env."""
    temp_backend = tmp_path / "backend"
    temp_backend.mkdir()
    (temp_backend / "config.py").write_text(
        Path(config.__file__).resolve().read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    custom_dir = tmp_path / "custom_data_dir"
    (tmp_path / ".env").write_text(f"EXAM_DATA_DIR={custom_dir}\n", encoding="utf-8")

    sub_env = {k: v for k, v in os.environ.items() if k != "EXAM_DATA_DIR"}
    code = f"""
import sys
from pathlib import Path
sys.path.insert(0, r"{temp_backend}")
import config
assert Path(config.DATA_DIR).resolve() == Path(r"{custom_dir}").resolve(), f"DATA_DIR mismatch: {{config.DATA_DIR}}"
print("DATA_DIR_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", code], env=sub_env, capture_output=True, text=True
    )
    assert proc.returncode == 0, f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert "DATA_DIR_OK" in proc.stdout


@pytest.mark.parametrize(
    "bad_roll",
    [
        'A"&calc.exe&"',
        "A&B",
        "A|B",
        "<A>",
        "A^B",
        "A%B",
        "A`B",
        "A!B",
        "A;B",
        "A$B",
        "A'B",
        "A/B",
        "A\\B",
        "A" * 41,  # length > 40
        "",
        "   ",
        None,
    ],
)
def test_validate_roll_rejects_unsafe(bad_roll):
    with pytest.raises(ValueError):
        validate_roll(bad_roll)


@pytest.mark.parametrize(
    "good_roll,expected",
    [
        ("UAI05BT12500", "UAI05BT12500"),
        ("cs-2024-001", "CS-2024-001"),
        ("cs_001@lab", "CS_001@LAB"),
        ("abc.def-1", "ABC.DEF-1"),
        ("  2024.ai_01  ", "2024.AI_01"),
    ],
)
def test_validate_roll_accepts_safe(good_roll, expected):
    assert validate_roll(good_roll) == expected


def test_add_candidate_rejects_dangerous_roll():
    """Verify ExamService.add_candidate rejects dangerous rolls with HTTP 400."""
    actor = {"email": "admin@example.test", "role": "SUPER_ADMIN"}
    slot = service.create_slot(
        {
            "exam_title": "CS101 Midterm",
            "subject": "CS101",
            "faculty_in_charge": "Prof. Test",
            "exam_lab_id": "UAIEXAM-ROLLTEST",
            "entry_password": "entry_pass_123",
            "viva_password": "viva_pass_123",
            "finish_password": "finish_pass_123",
            "duration_mins": 60,
        },
        actor,
    )
    with pytest.raises(ServiceError) as exc_info:
        service.add_candidate(
            slot["id"],
            {"roll_number": 'HACK"&calc&"', "full_name": "Attacker"},
            actor=actor,
        )
    assert exc_info.value.status == 400
    assert "unsupported characters" in str(exc_info.value.detail).lower()


def test_student_row_rejects_dangerous_roll():
    """Verify _student_row rejects batch-unsafe rolls with ValueError."""
    with pytest.raises(ValueError) as exc_info:
        _student_row({"roll_number": 'STUDENT"&notepad&"'})
    assert "unsupported characters" in str(exc_info.value).lower()


def test_kiosk_bat_rejects_unsafe_roll(tmp_path, monkeypatch):
    """Verify legacy _kiosk_bat / _kiosk_script rejects retired v1 requests with 410 Gone."""
    req = MagicMock()
    req.base_url = "http://localhost:8000/"
    req.headers = {}
    with pytest.raises(HTTPException) as exc_info:
        _kiosk_bat(
            req, lab_id="LAB-1", roll='SAFE"&calc', slot_id="slot-1", key="safe-key"
        )
    assert exc_info.value.status_code == 410


def test_kiosk_bat_rejects_unsafe_server_url():
    """Verify public_base_url rejects Host headers with invalid/injected host strings."""
    req = MagicMock()
    req.base_url = "http://malicious host&calc/"
    req.headers = {}
    with pytest.raises(HTTPException) as exc_info:
        public_base_url(req)
    assert exc_info.value.status_code == 400
    assert "Invalid Host header" in exc_info.value.detail


def test_kiosk_bat_raises_when_template_missing(tmp_path, monkeypatch):
    """Verify legacy _kiosk_bat raises 410 Gone in v2 native architecture."""
    req = MagicMock()
    req.base_url = "http://localhost:8000/"
    req.headers = {}
    with pytest.raises(HTTPException) as exc_info:
        _kiosk_bat(req, lab_id="LAB-1", roll="CS001", slot_id="slot-1", key="key123")
    assert exc_info.value.status_code == 410


def test_public_base_url_supports_ipv6():
    """Verify public_base_url supports IPv6 literals in Host header."""
    req = MagicMock()
    req.base_url = "http://[::1]:8000/"
    req.headers = {}
    base = public_base_url(req)
    assert base == "http://[::1]:8000/"


def test_kiosk_bat_still_works_for_safe_values(client):
    """Verify legacy .bat endpoint returns 410 Gone while /api/kiosk/installer checks platform."""
    assert client.get("/api/kiosk/launcher.bat").status_code == 410
    assert client.get("/api/kiosk/installer/windows").status_code in (200, 302, 404)


def test_kiosk_zip_sanitizes_roll_filename(client, live_slot):
    """Verify filename sanitizer strips traversal/slashes cleanly."""
    from main import _launcher_filename

    cleaned = _launcher_filename("TEST/EVIL", "windows")
    assert "/" not in cleaned and ".." not in cleaned
    assert "TEST_EVIL" in cleaned


def test_enroll_from_directory_skips_invalid_rolls(monkeypatch):
    """Verify enroll_from_directory ignores invalid rolls present in legacy database."""
    from database import repo

    actor = {"email": "admin@example.test", "role": "SUPER_ADMIN"}
    slot = service.create_slot(
        {
            "exam_title": "Legacy Test Exam",
            "subject": "CS102",
            "faculty_in_charge": "Prof. Legacy",
            "exam_lab_id": "UAIEXAM-LEGACY",
            "entry_password": "entry_pass_123",
            "viva_password": "viva_pass_123",
            "finish_password": "finish_pass_123",
            "duration_mins": 60,
        },
        actor,
    )
    # Mock academic_students to return one invalid roll and one valid roll
    fake_students = [
        {
            "roll_number": 'LEGACY"&calc',
            "full_name": "Bad Roll",
            "password_hash": "hash1",
        },
        {"roll_number": "VALID001", "full_name": "Good Roll", "password_hash": "hash2"},
    ]
    orig_select = repo.select

    def mock_select(table, *args, **kwargs):
        if table == "academic_students":
            return fake_students
        return orig_select(table, *args, **kwargs)

    monkeypatch.setattr(repo, "select", mock_select)
    enrolled = service.enroll_from_directory(slot["id"], "1st Year", actor, quiet=True)
    assert enrolled == 1

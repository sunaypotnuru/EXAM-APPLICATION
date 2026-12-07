"""Test suite for Docker Polyglot Runtime, Student Curricula Libraries, and Sandbox Privilege Dropping."""

import asyncio
import os
import stat
import pytest
from pathlib import Path

import polyglot_sandbox as ps


def test_student_curricula_libraries_importable():
    """Verify that all B.Tech and CBSE/ICSE required libraries can be imported cleanly."""
    required_libraries = [
        ("numpy", "NumPy"),
        ("pandas", "Pandas"),
        ("scipy", "SciPy"),
        ("matplotlib", "Matplotlib"),
        ("seaborn", "Seaborn"),
        ("sklearn", "Scikit-Learn"),
        ("tensorflow", "TensorFlow"),
        ("sympy", "SymPy"),
        ("PIL", "Pillow"),
        ("cv2", "OpenCV"),
        ("networkx", "NetworkX"),
        ("sqlalchemy", "SQLAlchemy"),
        ("requests", "Requests"),
        ("bs4", "BeautifulSoup4"),
        ("flask", "Flask"),
        ("pymysql", "PyMySQL"),
        ("psycopg2", "psycopg2-binary"),
        ("mysql.connector", "mysql-connector-python"),
        ("openpyxl", "OpenPyXL"),
    ]
    missing = []
    is_in_docker = (
        os.path.exists("/.dockerenv")
        or bool(os.environ.get("DOCKER_CONTAINER"))
        or ps.CAN_DROP_PRIVS
    )
    for module_name, display_name in required_libraries:
        if module_name == "tensorflow" and not is_in_docker:
            # Heavy deep learning framework (TensorFlow) is mandatory in the production Docker container,
            # but optional on lightweight host development runners.
            try:
                __import__(module_name)
            except ImportError:
                continue
            continue
        try:
            __import__(module_name)
        except ImportError as exc:
            missing.append(f"{display_name} ({module_name}): {exc}")

    assert not missing, f"Missing required libraries:\n" + "\n".join(missing)


@pytest.mark.asyncio
async def test_polyglot_privilege_dropping_and_permissions():
    """Verify workspace permissions and privilege dropping (POSIX / Docker environment)."""
    slot_id = "SLOT_PRIV_AUDIT"
    roll = "ROLL_AUDIT_01"
    files = [
        {
            "file_path": "audit.py",
            "file_content": "import os\nuid = getattr(os, 'getuid', lambda: 0)()\nprint('CURRENT_UID=' + str(uid))\n",
        }
    ]

    try:
        wdir, uid = ps.prepare_workspace(slot_id, roll, files)
        assert wdir.exists(), "Workspace directory must exist"

        if ps.CAN_DROP_PRIVS:
            assert uid is not None, "UID must be allocated when CAN_DROP_PRIVS is True"
            assert uid >= 200000, f"UID {uid} should be in sandbox range >= 200000"

            st = os.stat(wdir)
            mode = stat.S_IMODE(st.st_mode)
            assert (
                st.st_uid == uid
            ), f"Workspace owner {st.st_uid} must match allocated UID {uid}"
            assert (
                mode == 0o700
            ), f"Workspace permissions must be 0o700, found {oct(mode)}"

            assert not (wdir / ".manifest.json").exists(), "Manifest must not reside inside student-writable directory"
            manifest = ps._manifest_path(slot_id, roll)
            assert manifest.exists(), f"External manifest file missing at {manifest}"
            m_mode = stat.S_IMODE(os.stat(manifest).st_mode)
            assert (
                m_mode == 0o600
            ), f"Manifest file must be 0o600, found {oct(m_mode)}"

        res = await ps.execute(slot_id, roll, files, "audit.py")
        assert res["exit_code"] == 0, f"Execution failed: {res}"

        if ps.CAN_DROP_PRIVS:
            assert (
                f"CURRENT_UID={uid}" in res["stdout"]
            ), f"Student program did not drop privileges to UID {uid}. Output: {res['stdout']}"
    finally:
        ps.purge_workspace(slot_id, roll)

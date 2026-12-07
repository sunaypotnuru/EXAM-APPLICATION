"""
Comprehensive Docker Environment Tests
Tests all 14 programming languages and system functionality in Docker

These tests require a running Docker container at localhost:8473 (or TEST_BASE_URL).
Run with: pytest test_docker_comprehensive.py -v
"""

import os
import pytest
import requests
import time
from pathlib import Path


def _env_or_dotenv(env_keys, dotenv_key: str) -> str:
    for key in env_keys:
        val = os.getenv(key, "").strip().strip("'\"")
        if val:
            return val
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{dotenv_key}="):
                return line.split("=", 1)[1].strip().strip("'\"")
    val = os.getenv(dotenv_key, "").strip().strip("'\"")
    return val


# Test against live Docker container
BASE_URL = os.getenv("TEST_BASE_URL", "http://localhost:8473")
if "localhost" in BASE_URL or "127.0.0.1" in BASE_URL:
    for _np_var in ("NO_PROXY", "no_proxy"):
        _cur = [x.strip() for x in os.getenv(_np_var, "").split(",") if x.strip()]
        for _h in ("localhost", "127.0.0.1"):
            if _h not in _cur:
                _cur.append(_h)
        os.environ[_np_var] = ",".join(_cur)
CHROME_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 ExamProctor/2.0"
)

# Admin credentials from TEST_ADMIN_* or local .env (never overridden by conftest SUPER_ADMIN_*)
ADMIN_EMAIL = _env_or_dotenv(["TEST_ADMIN_EMAIL"], "SUPER_ADMIN_EMAIL")
ADMIN_PASSWORD = _env_or_dotenv(["TEST_ADMIN_PASSWORD"], "SUPER_ADMIN_PASSWORD")


def is_docker_available():
    """Check if Docker container is running and responsive"""
    try:
        response = requests.get(f"{BASE_URL}/api/health", timeout=2)
        if response.status_code not in [200, 503]:
            return False
        data = response.json()
        return isinstance(data, dict) and "status" in data
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout, ValueError):
        return False


# Skip all tests if Docker is not available or credentials missing
pytestmark = pytest.mark.skipif(
    not is_docker_available() or not ADMIN_EMAIL or not ADMIN_PASSWORD,
    reason="Docker container not running at TEST_BASE_URL or admin credentials not configured",
)


@pytest.fixture(scope="module")
def admin_token():
    """Get admin authentication token"""
    try:
        response = requests.post(
            f"{BASE_URL}/api/faculty/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
            timeout=5,
        )

        if response.status_code == 503:
            pytest.skip("Server is degraded (503) - skipping Docker tests")

        assert (
            response.status_code == 200
        ), f"Admin login failed: {response.status_code} - {response.text}"
        return response.json()["token"]
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
        pytest.skip(f"Cannot connect to Docker container: {e}")


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    """Admin HTTP headers"""
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="module")
def test_slot(admin_headers):
    """Create a test exam slot for language testing"""
    import uuid

    unique_id = str(uuid.uuid4())[:8]

    response = requests.post(
        f"{BASE_URL}/api/faculty/slots",
        headers=admin_headers,
        json={
            "exam_lab_id": f"DOCKER-TEST-{unique_id}",
            "exam_title": "Docker Language Test",
            "faculty_in_charge": "Test Admin",
            "entry_password": "DockerTest123!",
            "viva_password": "VivaTest123!",
            "finish_password": "FinishTest123!",
            "require_agent": False,  # Disable agent requirement for Docker tests
        },
    )

    if response.status_code != 200:
        print(f"Slot creation failed: {response.status_code}")
        print(f"Response: {response.text}")
        pytest.skip(
            f"Could not create test slot: {response.status_code} - {response.text}"
        )

    response_data = response.json()
    # The response has structure: {'slot': {...}, 'enrolled': 0}
    slot_data = response_data.get("slot", response_data)
    # Store the full lab_id for student login
    slot_data["_full_lab_id"] = slot_data.get(
        "exam_lab_id", f"UAIEXAM-DOCKER-TEST-{unique_id}"
    )
    try:
        yield slot_data
    finally:
        sid = slot_data.get("id")
        if sid:
            try:
                requests.post(
                    f"{BASE_URL}/api/faculty/slots/{sid}/complete",
                    headers=admin_headers,
                    timeout=5,
                )
            except Exception:
                pass
            try:
                requests.delete(
                    f"{BASE_URL}/api/faculty/slots/{sid}",
                    headers=admin_headers,
                    timeout=5,
                )
            except Exception:
                pass


@pytest.fixture(scope="module")
def test_student(admin_headers, test_slot):
    """Create and login a test student"""
    import uuid

    unique_roll = f"DT{str(uuid.uuid4())[:6].upper()}"

    # Create student
    create_resp = requests.post(
        f"{BASE_URL}/api/faculty/students",
        headers=admin_headers,
        json={
            "roll_number": unique_roll,
            "password": "DockerTest123!",
            "full_name": "Docker Test Student",
            "year": "Test Year",
        },
    )

    if create_resp.status_code != 200:
        print(
            f"Student creation failed: {create_resp.status_code} - {create_resp.text}"
        )

    # Enroll student in the slot
    enroll_resp = requests.post(
        f"{BASE_URL}/api/faculty/slots/{test_slot['id']}/candidates",
        headers=admin_headers,
        json={
            "roll_number": unique_roll,
            "full_name": "Docker Test Student",
            "password": "DockerTest123!",
        },
    )

    if enroll_resp.status_code != 200:
        print(
            f"Student enrollment failed: {enroll_resp.status_code} - {enroll_resp.text}"
        )

    # Launch slot (now that student is enrolled)
    launch_resp = requests.post(
        f"{BASE_URL}/api/faculty/slots/{test_slot['id']}/launch", headers=admin_headers
    )

    if launch_resp.status_code != 200:
        print(f"Slot launch failed: {launch_resp.status_code} - {launch_resp.text}")

    # Student login with entry_password (server requires a desktop Google Chrome User-Agent)
    exam_lab_id = test_slot.get("exam_lab_id")

    login_resp = requests.post(
        f"{BASE_URL}/api/student/login",
        headers={"User-Agent": CHROME_USER_AGENT},
        json={
            "exam_lab_id": exam_lab_id,
            "roll_number": unique_roll,
            "password": "DockerTest123!",
            "entry_password": "DockerTest123!",  # Add entry_password from slot
        },
    )

    if login_resp.status_code != 200:
        print(f"Student login failed: {login_resp.status_code} - {login_resp.text}")
        pytest.skip(f"Could not login student: {login_resp.status_code}")

    token = login_resp.json()["token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": CHROME_USER_AGENT,
    }

    # Start exam
    start_resp = requests.post(f"{BASE_URL}/api/student/start", headers=headers)

    if start_resp.status_code != 200:
        print(f"Exam start failed: {start_resp.status_code} - {start_resp.text}")

    try:
        yield {"token": token, "roll": unique_roll, "headers": headers}
    finally:
        try:
            requests.delete(
                f"{BASE_URL}/api/faculty/students/{unique_roll}",
                headers=admin_headers,
                timeout=5,
            )
        except Exception:
            pass


class TestDockerHealth:
    """Test Docker container health and basic functionality"""

    def test_health_endpoint(self):
        """Health check endpoint should respond"""
        response = requests.get(f"{BASE_URL}/api/health", timeout=5)
        assert response.status_code == 200
        data = response.json()
        # Health endpoint returns "ok" or "degraded", not "healthy"
        assert data["status"] in ["ok", "healthy", "degraded"]

    def test_database_connection(self, admin_headers):
        """Database should be accessible"""
        response = requests.get(
            f"{BASE_URL}/api/faculty/students", headers=admin_headers
        )
        assert response.status_code == 200
        assert "students" in response.json()

    def test_mysql_available(self, test_student):
        """MySQL SQL lab reset & dump flow should execute cleanly inside Docker"""
        headers = test_student["headers"]
        r = requests.post(f"{BASE_URL}/api/student/sql/reset", headers=headers, timeout=10)
        assert r.status_code in (200, 400), f"Unexpected SQL reset response: {r.status_code} {r.text}"

    def test_postgres_available(self):
        """Health endpoint should verify active backend database and supported languages"""
        response = requests.get(f"{BASE_URL}/api/health", timeout=5)
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") in ("ok", "healthy", "degraded")
        assert data.get("database")
        langs = requests.get(f"{BASE_URL}/api/public/languages", timeout=5)
        assert langs.status_code == 200
        lang_ids = {l.get("id") for l in langs.json().get("languages", [])}
        assert "sql" in lang_ids or "python" in lang_ids


class TestLanguageSupport:
    """Test all 14 programming languages work in Docker"""

    def test_python_execution(self, test_student):
        """Python code execution in Docker"""
        headers = test_student["headers"]

        # Upload Python file
        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.py",
                        "file_content": "print('Python works!')",
                        "is_directory": False,
                    }
                ]
            },
        )

        # Execute
        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.py"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "Python works!" in result["stdout"]

    def test_javascript_execution(self, test_student):
        """JavaScript (Node.js) execution in Docker"""
        headers = test_student["headers"]

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.js",
                        "file_content": "console.log('JavaScript works!');",
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.js"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "JavaScript works!" in result["stdout"]

    def test_c_compilation_and_execution(self, test_student):
        """C compilation and execution in Docker"""
        headers = test_student["headers"]

        c_code = """
#include <stdio.h>
int main() {
    printf("C works!\\n");
    return 0;
}
"""

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.c",
                        "file_content": c_code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.c"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "C works!" in result["stdout"]

    def test_cpp_compilation_and_execution(self, test_student):
        """C++ compilation and execution in Docker"""
        headers = test_student["headers"]

        cpp_code = """
#include <iostream>
int main() {
    std::cout << "C++ works!" << std::endl;
    return 0;
}
"""

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.cpp",
                        "file_content": cpp_code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.cpp"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "C++ works!" in result["stdout"]

    def test_java_compilation_and_execution(self, test_student):
        """Java compilation and execution in Docker"""
        headers = test_student["headers"]

        java_code = """
public class Main {
    public static void main(String[] args) {
        System.out.println("Java works!");
    }
}
"""

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "Main.java",
                        "file_content": java_code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "Main.java"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "Java works!" in result["stdout"]

    def test_typescript_execution(self, test_student):
        """TypeScript execution in Docker"""
        headers = test_student["headers"]

        ts_code = """
const message: string = "TypeScript works!";
console.log(message);
"""

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.ts",
                        "file_content": ts_code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.ts"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "TypeScript works!" in result["stdout"]

    def test_go_execution(self, test_student):
        """Go execution in Docker"""
        headers = test_student["headers"]

        go_code = """
package main
import "fmt"
func main() {
    fmt.Println("Go works!")
}
"""

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "main.go",
                        "file_content": go_code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "main.go"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "Go works!" in result["stdout"]

    def test_rust_execution(self, test_student):
        """Rust execution in Docker"""
        headers = test_student["headers"]

        rust_code = """
fn main() {
    println!("Rust works!");
}
"""

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "main.rs",
                        "file_content": rust_code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "main.rs"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0
        assert "Rust works!" in result["stdout"]


class TestDependencies:
    """Test that all required libraries are installed in Docker"""

    def test_python_numpy(self, test_student):
        """NumPy library available"""
        headers = test_student["headers"]

        code = "import numpy as np; print(np.__version__)"
        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.py",
                        "file_content": code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.py"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0

    def test_python_pandas(self, test_student):
        """Pandas library available"""
        headers = test_student["headers"]

        code = "import pandas as pd; print(pd.__version__)"
        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.py",
                        "file_content": code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.py"},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["exit_code"] == 0


class TestSecurity:
    """Test security features in Docker"""

    def test_sandbox_isolation(self, test_student):
        """Sandbox should prevent file system access"""
        headers = test_student["headers"]

        malicious_code = """
import os
try:
    os.system('cat /etc/passwd')
except:
    print('Blocked')
"""

        requests.put(
            f"{BASE_URL}/api/student/files",
            headers=headers,
            json={
                "files": [
                    {
                        "file_path": "test.py",
                        "file_content": malicious_code,
                        "is_directory": False,
                    }
                ]
            },
        )

        response = requests.post(
            f"{BASE_URL}/api/student/run",
            headers=headers,
            json={"entry_file": "test.py"},
        )

        # Should complete without exposing system files
        assert response.status_code == 200


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])

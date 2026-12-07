import pytest
from conftest import auth, student_login


@pytest.fixture(scope="module")
def pkg_student(client, fac):
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": "PKGSTUDENT01",
            "full_name": "Package Tester",
            "year": "2nd Year",
            "password": "pw-pkg",
        },
    )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-PKG-TEST",
            "exam_title": "Curriculum Packages Test",
            "subject_id": "sub-pkg-01",
            "faculty_in_charge": "Dr. Curriculum",
            "target_year": "2nd Year",
            "entry_password": "enter-pkg",
            "viva_password": "viva-pkg",
            "finish_password": "finish-pkg",
            "duration_mins": 60,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "max_violations": 50,
            "rolls": ["PKGSTUDENT01"],
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    assert (
        client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code
        == 200
    )
    h = auth(
        student_login(
            client, slot["exam_lab_id"], "PKGSTUDENT01", "pw-pkg", entry="enter-pkg"
        )
    )
    assert client.post("/api/student/start", headers=h).json()["status"] == "ACTIVE"
    try:
        yield h
    finally:
        client.post(f"/api/faculty/slots/{slot['id']}/end", headers=fac)


def test_btech_and_highschool_packages_in_sandbox(client, pkg_student):
    code = """
import sympy as sp
import cv2
import PIL
import networkx as nx
import sqlalchemy
import statsmodels
import numpy as np
import pandas as pd
import scipy
import sklearn

# 1. 11th & 12th CBSE/ICSE Mathematics & CS (SymPy Calculus + Pandas)
x = sp.Symbol('x')
f = x**3 + 2*x + 1
df = sp.diff(f, x)

df_data = pd.DataFrame({'a': [1, 2, 3], 'b': [4, 5, 6]})
mean_b = df_data['b'].mean()

# 2. B.Tech Computer Science & Core (NetworkX Graphs + OpenCV + SciPy)
G = nx.Graph()
G.add_edge('A', 'B')
G.add_edge('B', 'C')
path_len = nx.shortest_path_length(G, 'A', 'C')

mat = np.zeros((16, 16, 3), dtype=np.uint8)
gray = cv2.cvtColor(mat, cv2.COLOR_BGR2GRAY)

print(f"DERIVATIVE={df}")
print(f"PANDAS_MEAN={mean_b}")
print(f"GRAPH_PATH_LEN={path_len}")
print(f"CV2_GRAY_SHAPE={gray.shape}")
print("ALL_COLLEGE_CURRICULUM_PACKAGES_SUCCESS")
"""
    client.put(
        "/api/student/files",
        headers=pkg_student,
        json={"files": [{"file_path": "solution.py", "file_content": code}]},
    )
    res = client.post(
        "/api/student/run", headers=pkg_student, json={"entry_file": "solution.py"}
    ).json()
    assert res.get("exit_code") == 0, f"Execution failed: {res}"
    stdout = res.get("stdout", "")
    assert "DERIVATIVE=3*x**2 + 2" in stdout
    assert "PANDAS_MEAN=5.0" in stdout
    assert "GRAPH_PATH_LEN=2" in stdout
    assert "CV2_GRAY_SHAPE=(16, 16)" in stdout
    assert "ALL_COLLEGE_CURRICULUM_PACKAGES_SUCCESS" in stdout

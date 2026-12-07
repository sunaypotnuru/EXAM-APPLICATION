"""SQL labs on the real MySQL(MariaDB) and PostgreSQL servers (skipped if unreachable).
Run with:  TEST_MYSQL_HOST=... MYSQL_ROOT_PASSWORD=... TEST_POSTGRES_HOST=... POSTGRES_PASSWORD=... pytest
"""

import pytest

from conftest import auth, student_login

SCRIPTS = {
    "sqlite": (
        "DROP TABLE IF EXISTS emp;\nCREATE TABLE emp(id INT PRIMARY KEY, name VARCHAR(20), sal INT);\n"
        "INSERT INTO emp VALUES (1,'Asha',100),(2,'Ravi',250);\n"
        "UPDATE emp SET sal = sal + 5;\n"
        "SELECT SUM(sal) AS total FROM emp;\n",
        "360",
    ),
    "mysql": (
        "DROP TABLE IF EXISTS emp;\nCREATE TABLE emp(id INT PRIMARY KEY, name VARCHAR(20), sal INT);\n"
        "INSERT INTO emp VALUES (1,'Asha',100),(2,'Ravi',250);\n"
        "DELIMITER //\nCREATE PROCEDURE raise_sal(IN p INT) BEGIN UPDATE emp SET sal = sal + p; END//\nDELIMITER ;\n"
        "CALL raise_sal(5);\nSELECT SUM(sal) AS total FROM emp;\n",
        "360",
    ),
    "postgresql": (
        "DROP TABLE IF EXISTS emp;\nCREATE TABLE emp(id INT PRIMARY KEY, name VARCHAR(20), sal INT);\n"
        "INSERT INTO emp VALUES (1,'Asha',100),(2,'Ravi',250);\n"
        "CREATE OR REPLACE FUNCTION tot() RETURNS INT AS $$ SELECT SUM(sal)::INT FROM emp $$ LANGUAGE sql;\n"
        "SELECT tot() AS total;\n",
        "350",
    ),
}
CHECK_OTHER = "SELECT COUNT(*) AS c FROM emp;\n"


def _slot(client, fac, dialect, n, rolls):
    lab = f"UAIEXAM-SQL-{dialect[:2].upper()}"
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": lab,
            "exam_title": f"SQL {dialect}",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. T",
            "target_year": "3rd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 30,
            "num_sets": 1,
            "sql_dialect": dialect,
            "max_violations": 50,
            "rolls": rolls,
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    assert (
        client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code
        == 200
    )
    return slot


@pytest.mark.parametrize("dialect", ["sqlite", "mysql", "postgresql"])
def test_sql_dialect_lab(client, fac, dialect):
    from sql_engines import sql_engines

    ok, msg = sql_engines.status(dialect, force=True)
    if not ok:
        pytest.skip(f"{dialect} server unavailable: {msg}")
    r0 = f"SQL{dialect[:2].upper()}00"
    r1 = f"SQL{dialect[:2].upper()}01"
    for r_num in (r0, r1):
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={
                "roll_number": r_num,
                "full_name": r_num,
                "year": "3rd Year",
                "password": "pw-test",
            },
        )
    slot = _slot(client, fac, dialect, 2, [r0, r1])
    script, expect = SCRIPTS[dialect]
    h1 = auth(
        student_login(client, slot["exam_lab_id"], r0, "pw-test", entry="enter-1")
    )
    h2 = auth(
        student_login(client, slot["exam_lab_id"], r1, "pw-test", entry="enter-1")
    )
    for h in (h1, h2):
        assert client.post("/api/student/start", headers=h).json()["status"] == "ACTIVE"
    client.put(
        "/api/student/files",
        headers=h1,
        json={"files": [{"file_path": "lab.sql", "file_content": script}]},
    )
    r = client.post(
        "/api/student/run", headers=h1, json={"entry_file": "lab.sql"}
    ).json()
    assert r["exit_code"] == 0 and expect in r["stdout"], (r["stdout"], r["stderr"])
    # a second student has a private database: the first student's table must not exist
    client.put(
        "/api/student/files",
        headers=h2,
        json={"files": [{"file_path": "chk.sql", "file_content": CHECK_OTHER}]},
    )
    r2 = client.post(
        "/api/student/run", headers=h2, json={"entry_file": "chk.sql"}
    ).json()
    assert r2["exit_code"] != 0 or "2" not in r2["stdout"].split(), r2
    # bad SQL surfaces an error
    client.put(
        "/api/student/files",
        headers=h1,
        json={"files": [{"file_path": "bad.sql", "file_content": "SELEC 1;\n"}]},
    )
    rb = client.post(
        "/api/student/run", headers=h1, json={"entry_file": "bad.sql"}
    ).json()
    assert (
        "error" in (rb["stderr"] + rb["stdout"]).lower()
    ), rb  # labs continue after an error (--force), but it is shown
    # evidence dump works for every SQL dialect (ensures pg_dump/mariadb-dump compatibility)
    import polyglot_sandbox as sandbox

    wdir = sandbox.workspace_dir(slot["id"], r0)
    dumped = sql_engines.dump(dialect, slot["id"], r0, wdir=wdir)
    assert dumped, f"{dialect} evidence dump returned empty/None"
    if dialect in ("mysql", "postgresql"):
        assert b"emp" in dumped, f"{dialect} dump missing table emp"
    # reset wipes the database
    assert client.post("/api/student/sql/reset", headers=h1).status_code == 200

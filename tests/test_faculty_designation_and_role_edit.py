import pytest
from main import repo

@pytest.fixture
def auth_roles(client):
    super_admin_email = "admin@example.test"
    super_admin_pw = "TestAdmin#2026"
    r = client.post("/api/faculty/login", json={"email": super_admin_email, "password": super_admin_pw})
    assert r.status_code == 200, r.text
    admin_token = r.json()["token"]
    admin_hdr = {"Authorization": f"Bearer {admin_token}"}

    # Create test faculty
    fac_email = "faculty.edit.test@example.test"
    fac_pw = "FacultySecure#123"
    client.delete(f"/api/faculty/users/{fac_email}", headers=admin_hdr)
    r2 = client.post("/api/faculty/users", json={
        "email": fac_email,
        "password": fac_pw,
        "full_name": "Dr. Promo Candidate",
        "role": "FACULTY",
        "designation": "Assistant Professor",
        "department": "Computer Science & AI"
    }, headers=admin_hdr)
    assert r2.status_code == 200, r2.text

    # Login test faculty
    rf = client.post("/api/faculty/login", json={"email": fac_email, "password": fac_pw})
    fac_token = rf.json()["token"]
    fac_hdr = {"Authorization": f"Bearer {fac_token}"}

    # Create test invigilator
    inv_email = "invig.edit.test@example.test"
    inv_pw = "Invigilator#123"
    client.delete(f"/api/faculty/users/{inv_email}", headers=admin_hdr)
    client.post("/api/faculty/users", json={
        "email": inv_email,
        "password": inv_pw,
        "full_name": "Mr. Exam Invigilator",
        "role": "INVIGILATOR",
        "designation": "Invigilator",
        "department": "Computer Science & AI"
    }, headers=admin_hdr)
    ri = client.post("/api/faculty/login", json={"email": inv_email, "password": inv_pw})
    inv_token = ri.json()["token"]
    inv_hdr = {"Authorization": f"Bearer {inv_token}"}

    return {
        "admin_hdr": admin_hdr,
        "admin_email": super_admin_email,
        "fac_hdr": fac_hdr,
        "fac_email": fac_email,
        "inv_hdr": inv_hdr,
        "inv_email": inv_email,
    }

def test_add_faculty_with_designation(client, auth_roles):
    admin_hdr = auth_roles["admin_hdr"]
    email = "new.faculty.desig@example.test"
    repo.delete("faculty_users", {"email": email})
    
    # 1. Create with designation "Assistant Professor"
    res = client.post("/api/faculty/users", headers=admin_hdr, json={
        "email": email,
        "password": "Password#2026Strong",
        "full_name": "Dr. Brand New",
        "role": "FACULTY",
        "designation": "Assistant Professor",
        "department": "Computer Science & AI"
    })
    assert res.status_code == 200, res.text
    users = res.json().get("users", [])
    target = next((u for u in users if u["email"] == email), None)
    assert target is not None
    assert target["designation"] == "Assistant Professor"
    assert target["role"] == "FACULTY"
    
    # Cleanup
    client.delete(f"/api/faculty/users/{email}", headers=admin_hdr)

def test_edit_faculty_designation_promotion(client, auth_roles):
    admin_hdr = auth_roles["admin_hdr"]
    email = auth_roles["fac_email"]
    
    # 2. Promote to Associate Professor
    res = client.put(f"/api/faculty/users/{email}", headers=admin_hdr, json={
        "designation": "Associate Professor",
        "department": "Data Science & AI"
    })
    assert res.status_code == 200, res.text
    users = res.json().get("users", [])
    target = next((u for u in users if u["email"] == email), None)
    assert target["designation"] == "Associate Professor"
    assert target["department"] == "Data Science & AI"
    
    # 3. Promote to Professor and Head of Department (HOD)
    res2 = client.put(f"/api/faculty/users/{email}", headers=admin_hdr, json={
        "designation": "Head of Department (HOD)",
        "full_name": "Prof. Dr. Promo Candidate"
    })
    assert res2.status_code == 200
    target2 = next((u for u in res2.json().get("users", []) if u["email"] == email), None)
    assert target2["designation"] == "Head of Department (HOD)"
    assert target2["full_name"] == "Prof. Dr. Promo Candidate"

def test_edit_faculty_role_changes(client, auth_roles):
    admin_hdr = auth_roles["admin_hdr"]
    email = auth_roles["fac_email"]
    
    # Change from FACULTY to INVIGILATOR
    res = client.put(f"/api/faculty/users/{email}", headers=admin_hdr, json={
        "role": "INVIGILATOR"
    })
    assert res.status_code == 200
    target = next((u for u in res.json().get("users", []) if u["email"] == email), None)
    assert target["role"] == "INVIGILATOR"
    
    # Change from INVIGILATOR back to FACULTY
    res2 = client.put(f"/api/faculty/users/{email}", headers=admin_hdr, json={
        "role": "FACULTY"
    })
    assert res2.status_code == 200
    target2 = next((u for u in res2.json().get("users", []) if u["email"] == email), None)
    assert target2["role"] == "FACULTY"
    
    # Promote from FACULTY to SUPER_ADMIN
    res3 = client.put(f"/api/faculty/users/{email}", headers=admin_hdr, json={
        "role": "SUPER_ADMIN"
    })
    assert res3.status_code == 200
    target3 = next((u for u in res3.json().get("users", []) if u["email"] == email), None)
    assert target3["role"] == "SUPER_ADMIN"

def test_self_demotion_and_disable_protection(client, auth_roles):
    admin_hdr = auth_roles["admin_hdr"]
    admin_email = auth_roles["admin_email"]
    
    # Super admin cannot demote their own account
    res = client.put(f"/api/faculty/users/{admin_email}", headers=admin_hdr, json={
        "role": "FACULTY"
    })
    assert res.status_code == 400
    assert "demote" in res.json()["detail"].lower()
    
    # Super admin cannot disable their own account
    res2 = client.put(f"/api/faculty/users/{admin_email}", headers=admin_hdr, json={
        "is_active": False
    })
    assert res2.status_code == 400
    assert "disable" in res2.json()["detail"].lower()
    
    # But Super Admin CAN update their own designation or full name!
    res3 = client.put(f"/api/faculty/users/{admin_email}", headers=admin_hdr, json={
        "designation": "Dean & Professor"
    })
    assert res3.status_code == 200
    target = next((u for u in res3.json().get("users", []) if u["email"] == admin_email), None)
    assert target["designation"] == "Dean & Professor"

def test_non_admin_cannot_edit_users(client, auth_roles):
    fac_hdr = auth_roles["fac_hdr"]
    inv_hdr = auth_roles["inv_hdr"]
    
    # Faculty cannot edit users
    res = client.put("/api/faculty/users/anyuser@test.edu", headers=fac_hdr, json={
        "designation": "Professor"
    })
    assert res.status_code == 403
    
    # Invigilator cannot edit users
    res2 = client.put("/api/faculty/users/anyuser@test.edu", headers=inv_hdr, json={
        "designation": "Professor"
    })
    assert res2.status_code == 403

def test_invalid_role_rejected(client, auth_roles):
    admin_hdr = auth_roles["admin_hdr"]
    email = auth_roles["fac_email"]
    res = client.put(f"/api/faculty/users/{email}", headers=admin_hdr, json={
        "role": "SYSTEM_HACKER"
    })
    assert res.status_code == 400
    assert "invalid role" in res.json()["detail"].lower()

def test_me_and_login_return_updated_designation(client, auth_roles):
    admin_hdr = auth_roles["admin_hdr"]
    fac_email = auth_roles["fac_email"]
    fac_pw = "FacultySecure#123"

    # 1. Verify /api/faculty/me returns designation
    rf = client.post("/api/faculty/login", json={"email": fac_email, "password": fac_pw})
    assert rf.status_code == 200
    assert rf.json()["faculty"]["designation"] == "Assistant Professor"
    fac_token = rf.json()["token"]
    fac_hdr = {"Authorization": f"Bearer {fac_token}"}

    me_res = client.get("/api/faculty/me", headers=fac_hdr)
    assert me_res.status_code == 200
    assert me_res.json()["designation"] == "Assistant Professor"

    # 2. Admin promotes faculty to "Professor"
    upd_res = client.put(f"/api/faculty/users/{fac_email}", headers=admin_hdr, json={
        "designation": "Professor"
    })
    assert upd_res.status_code == 200

    # 3. Verify /api/faculty/me returns the newly updated designation immediately
    me_res2 = client.get("/api/faculty/me", headers=fac_hdr)
    assert me_res2.status_code == 200
    assert me_res2.json()["designation"] == "Professor"

    # 4. Verify new login also returns the newly updated designation
    rf2 = client.post("/api/faculty/login", json={"email": fac_email, "password": fac_pw})
    assert rf2.status_code == 200
    assert rf2.json()["faculty"]["designation"] == "Professor"

def test_cleanup_test_users(client, auth_roles):
    admin_hdr = auth_roles["admin_hdr"]
    client.delete(f"/api/faculty/users/{auth_roles['fac_email']}", headers=admin_hdr)
    client.delete(f"/api/faculty/users/{auth_roles['inv_email']}", headers=admin_hdr)

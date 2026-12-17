"""Regression tests for slot camera toggle, camless desktop exemption, Windows Bluetooth zero-penalty, and Publish/Unpublish UI/backend wiring."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPROCTOR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
)

sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "client_agent"))


def test_enable_camera_proctoring_toggle_and_camless_exemption(client, fac):
    # 1. Default ON (`enable_camera_proctoring: True`) on slot creation
    r_def = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAICAMDEF01",
            "exam_title": "Default Camera Slot",
            "subject_code": "CS201",
            "subject_name": "Algorithms",
            "faculty_in_charge": "Dr. Cam",
            "duration_mins": 60,
            "num_sets": 1,
            "require_agent": False,
            "entry_password": "enter-cam1",
            "viva_password": "viva-cam1",
            "finish_password": "finish-cam1",
        },
    )
    assert r_def.status_code == 200, r_def.text
    slot1 = r_def.json()["slot"]
    assert slot1["enable_camera_proctoring"] is True
    sid1 = slot1["id"]

    # Enroll two students: STU_NOCAM (desktop without camera) & STU_CAM (laptop with camera)
    for roll, name in (("UAICAM_NO01", "Desktop Student"), ("UAICAM_YES01", "Laptop Student")):
        assert client.post(
            "/api/faculty/students",
            headers=fac,
            json={"roll_number": roll, "full_name": name, "year": "2nd Year", "password": "pw-cam"},
        ).status_code == 200
        assert client.post(
            f"/api/faculty/slots/{sid1}/candidates",
            headers=fac,
            json={"roll_number": roll, "full_name": name},
        ).status_code == 200

    assert client.post(f"/api/faculty/slots/{sid1}/launch", headers=fac).status_code == 200

    # Student without camera logs in and reports CAMERA_HARDWARE_ABSENT
    l_no = client.post(
        "/api/student/login",
        json={"roll_number": "UAICAM_NO01", "password": "pw-cam", "exam_lab_id": "UAICAMDEF01", "entry_password": "enter-cam1"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert l_no.status_code == 200, l_no.text
    hdr_no = {"Authorization": f"Bearer {l_no.json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    st_no = client.get("/api/student/state", headers=hdr_no)
    assert st_no.status_code == 200, st_no.text
    assert st_no.json()["slot"]["enable_camera_proctoring"] is True
    assert client.post("/api/student/start", headers=hdr_no, json={"vm_hint": ""}).status_code == 200

    res_abs = client.post(
        "/api/student/telemetry",
        headers=hdr_no,
        json={"event_type": "CAMERA_HARDWARE_ABSENT", "details": {"detail": "No camera", "has_camera": False}},
    )
    assert res_abs.status_code == 200, res_abs.text
    assert res_abs.json().get("points_added", 0) == 0
    assert res_abs.json().get("violation_points", 0) == 0

    # Even if any camera strike telemetry arrives after CAMERA_HARDWARE_ABSENT, it is suppressed with 0 points
    for ev_type in ("CAMERA_BLOCKED", "NO_FACE", "MULTIPLE_FACES"):
        r_blk = client.post(
            "/api/student/telemetry",
            headers=hdr_no,
            json={"event_type": ev_type, "details": {"detail": "test"}},
        )
        assert r_blk.status_code == 200, r_blk.text
        rj = r_blk.json()
        assert rj.get("suppressed") is True
        assert rj.get("points_added", 0) == 0
        assert rj.get("violation_points", 0) == 0

    # Student WITH camera on same slot still gets penalized for CAMERA_BLOCKED
    l_yes = client.post(
        "/api/student/login",
        json={"roll_number": "UAICAM_YES01", "password": "pw-cam", "exam_lab_id": "UAICAMDEF01", "entry_password": "enter-cam1"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert l_yes.status_code == 200
    hdr_yes = {"Authorization": f"Bearer {l_yes.json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    assert client.post("/api/student/start", headers=hdr_yes, json={"vm_hint": ""}).status_code == 200
    r_cam_blk = client.post(
        "/api/student/telemetry",
        headers=hdr_yes,
        json={"event_type": "CAMERA_BLOCKED", "details": {"detail": "Permission denied", "has_camera": True}},
    )
    assert r_cam_blk.status_code == 200
    assert r_cam_blk.json().get("violation_points", 0) >= 2

    # 2. Live slot toggle OFF (`enable_camera_proctoring: False`) is allowed while LAUNCHED and suppresses camera events
    upd = client.put(
        f"/api/faculty/slots/{sid1}",
        headers=fac,
        json={"enable_camera_proctoring": False},
    )
    assert upd.status_code == 200, upd.text
    assert (upd.json().get("slot") or upd.json()).get("enable_camera_proctoring") is False

    r_cam_after = client.post(
        "/api/student/telemetry",
        headers=hdr_yes,
        json={"event_type": "NO_FACE", "details": {"detail": "none"}},
    )
    assert r_cam_after.status_code == 200
    assert r_cam_after.json().get("suppressed") is True


def test_bluetooth_zero_penalty_and_windows_radio_wiring(client, fac):
    from exam_service import EVENT_RULES

    sev, pts, _lbl = EVENT_RULES["BLUETOOTH_AUDIO_BLOCKED"]
    assert sev == "INFO"
    assert pts == 0

    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIBTZERO01",
            "exam_title": "Bluetooth Zero Penalty Exam",
            "subject_code": "CS202",
            "subject_name": "Systems",
            "faculty_in_charge": "Dr. BT",
            "duration_mins": 45,
            "num_sets": 1,
            "require_agent": False,
            "auto_lock": True,
            "max_violations": 2,
            "entry_password": "enter-bt1",
            "viva_password": "viva-bt1",
            "finish_password": "finish-bt1",
        },
    )
    assert r_slot.status_code == 200
    sid = r_slot.json()["slot"]["id"]
    roll = "UAIBT01"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "BT Student", "year": "2nd Year", "password": "pw-bt"},
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{sid}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "BT Student"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200

    slog = client.post(
        "/api/student/login",
        json={"roll_number": roll, "password": "pw-bt", "exam_lab_id": "UAIBTZERO01", "entry_password": "enter-bt1"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    hdr = {"Authorization": f"Bearer {slog.json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    assert client.post("/api/student/start", headers=hdr, json={"vm_hint": ""}).status_code == 200

    # Even multiple Bluetooth notifications never add violation points or trigger auto-lock
    bt_res = client.post(
        "/api/student/telemetry",
        headers=hdr,
        json={"event_type": "BLUETOOTH_AUDIO_BLOCKED", "details": {"detail": "Earbuds disconnected"}},
    )
    assert bt_res.status_code == 200
    assert bt_res.json().get("violation_points", 0) == 0
    assert bt_res.json().get("is_locked") is False

    # Verify Windows service + proctor agent wire WinRT Bluetooth Radio Off/On + PnP disable/restore
    pa_src = (ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    ws_src = (ROOT / "client_agent" / "windows_service.py").read_text(encoding="utf-8")
    assert "_win_bluetooth_radio_set" in pa_src
    assert "Windows.Devices.Radios.Radio" in pa_src
    assert "orig_bt_radio.json" in pa_src
    assert "Get-PnpDevice -Class Bluetooth" in ws_src
    assert "ConfigManagerErrorCode -eq 22" in ws_src


def test_publish_and_unpublish_round_trip_and_ui_wiring(client, fac):
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIPUBRT01",
            "exam_title": "Publish Unpublish Round Trip",
            "subject_code": "CS305",
            "subject_name": "DBMS",
            "faculty_in_charge": "Prof. Pub",
            "exam_type": "MCQ",
            "duration_mins": 30,
            "num_sets": 1,
            "require_agent": False,
            "entry_password": "enter-pubrt",
            "finish_password": "finish-pubrt",
        },
    )
    assert r_slot.status_code == 200
    sid = r_slot.json()["slot"]["id"]
    roll = "UAIPUBRT01_S1"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "Pub Student", "year": "2nd Year", "password": "pw-pub"},
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{sid}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Pub Student"},
    ).status_code == 200
    assert (
        client.put(
            f"/api/faculty/slots/{sid}/papers/SET_A",
            headers=fac,
            json={
                "title": "Publish Roundtrip MCQ",
                "description": "",
                "questions": [
                    {
                        "id": "q1",
                        "question": "Roundtrip Q1?",
                        "options": [
                            {"id": "A", "text": "Yes"},
                            {"id": "B", "text": "No"},
                        ],
                        "correct_option": "A",
                        "points": 5.0,
                    }
                ],
            },
        ).status_code
        == 200
    )
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/complete", headers=fac).status_code == 200

    plog = client.post(
        "/api/student/portal-login",
        json={"identifier": roll, "password": "pw-pub"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert plog.status_code == 200
    phdr = {"Authorization": f"Bearer {plog.json()['token']}", "User-Agent": EXAMPROCTOR_UA}

    # Toggle Publish -> Unpublish -> Publish -> Unpublish and check all endpoints each step
    for expected in (True, False, True, False):
        r_pub = client.post(
            f"/api/faculty/slots/{sid}/publish-results",
            headers=fac,
            json={"published": expected},
        )
        assert r_pub.status_code == 200, r_pub.text
        assert r_pub.json()["results_published"] is expected
        if not expected:
            assert r_pub.json().get("results_published_at") is None

        det = client.get(f"/api/faculty/slots/{sid}", headers=fac)
        assert det.status_code == 200
        assert det.json()["results_published"] is expected

        portal_list = client.get("/api/student/portal/exams", headers=phdr)
        assert portal_list.status_code == 200
        comp = portal_list.json()["completed"]
        assert any(c["slot_id"] == sid and c["results_published"] is expected for c in comp)

        tr = client.get(f"/api/student/portal/exams/{sid}/transcript", headers=phdr)
        assert tr.status_code == (200 if expected else 403)

    # Verify UI instant-sync & camless hardware detection wiring
    rt_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "ResultsTab.jsx").read_text(encoding="utf-8")
    sd_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "SlotDetailPage.jsx").read_text(encoding="utf-8")
    wc_src = (ROOT / "frontend" / "src" / "components" / "Student" / "WebcamCapture.jsx").read_text(encoding="utf-8")
    sf_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "SlotFormModal.jsx").read_text(encoding="utf-8")
    spd_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    assert "const updated = await facultyApi.publishResults" in rt_src
    assert "onSlotUpdated?.(updated)" in rt_src
    assert "setData((prev) => (prev?.slot ? { ...prev, slot: updated } : updated))" in sd_src
    assert "copyToClipboard" in sd_src
    assert "CAMERA_HARDWARE_ABSENT" in wc_src and "enumerateDevices" in wc_src
    assert "enable_camera_proctoring" in sf_src
    assert "silentSync" in spd_src

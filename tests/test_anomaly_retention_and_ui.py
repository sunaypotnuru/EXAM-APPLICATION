import pytest
import time

try:
    from backend.exam_service import service
    from backend.database import repo
except ImportError:
    from exam_service import service
    from database import repo

def test_anomaly_count_preserved_across_workstation_unlock():
    actor = {
        "email": f"prof.test.{int(time.time())}@universalai.in",
        "full_name": "Prof. Test Anomaly",
        "role": "FACULTY",
        "department": "CSE"
    }
    
    # 1. Create a clean slot using standard service API
    slot_data = {
        "exam_lab_id": f"EXAM-{int(time.time()) % 10000:04d}",
        "exam_title": "Anomaly Retention Unit Test",
        "subject_name": "Proctoring Integrity",
        "entry_password": "entry_anom_test",
        "viva_password": "viva_anom_test",
        "finish_password": "fin_anom_test",
        "faculty_in_charge": actor["full_name"],
        "duration_mins": 60,
        "max_violations": 5,
        "auto_lock": True
    }
    slot = service.create_slot(slot_data, actor)
    
    # 2. Add test candidate
    roll = f"ANOM{int(time.time()) % 100000:05d}"
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": roll,
            "password": "test_password_123",
            "full_name": "Test Student Anomaly"
        },
        actor
    )
    service.launch_slot(slot["id"], actor)
    slot = service.get_slot(slot["id"], use_cache=False)
    service.start_exam(slot, cand)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    assert cand is not None
    assert cand.get("violation_points", 0) == 0
    
    # 3. Log 4 distinct anomalies
    service.log_event(slot, cand, "TAB_SWITCH", {"detail": "Switched tab to browser"})
    service.log_event(slot, cand, "DEVTOOLS_ATTEMPT", {"detail": "Inspect element key pressed"})
    service.log_event(slot, cand, "MULTIPLE_FACES", {"detail": "Two faces detected in webcam"})
    service.log_event(slot, cand, "SECONDARY_DISPLAY", {"detail": "External monitor connected"})
    
    # 4. Check candidate summaries before unlock
    summaries = service.candidate_summaries(slot["id"])
    c_summary = next((c for c in summaries if c["roll_number"] == roll), None)
    assert c_summary is not None, "Candidate summary must exist"
    assert c_summary["total_violations"] >= 3, f"Expected at least 3 anomalies, got {c_summary['total_violations']}"
    assert c_summary["total_anomalies"] >= 3, f"Expected total_anomalies >= 3, got {c_summary['total_anomalies']}"
    initial_violations = c_summary["total_violations"]

    # 5. Candidate is auto-locked because points reached max_violations (5)
    cand_fresh = service.get_candidate(slot["id"], roll, fresh=True)
    assert cand_fresh.get("is_locked") is True

    # 6. Unlock workstation (simulating invigilator unblocking student)
    unlocked_cand = service.set_lock(slot["id"], roll, False, actor)
    assert unlocked_cand["is_locked"] is False
    assert unlocked_cand["violation_points"] == 0, "Active strike points must reset to 0 so student can continue"

    # 7. CRITICAL VERIFICATION:
    # Lifetime anomaly count MUST REMAIN intact (e.g. >= 3), NOT reset to 0!
    summaries_after = service.candidate_summaries(slot["id"])
    c_after = next((c for c in summaries_after if c["roll_number"] == roll), None)
    assert c_after is not None
    assert c_after["violation_points"] == 0, "Active strike points should be 0"
    assert c_after["total_violations"] == initial_violations, f"CRITICAL: Historical anomaly count was changed! Expected {initial_violations}, got {c_after['total_violations']}"
    assert c_after["total_anomalies"] == initial_violations, f"CRITICAL: Lifetime anomalies wiped! Expected {initial_violations}, got {c_after['total_anomalies']}"
    
    # Clean up test slot
    try:
        service.remove_slot(slot["id"], actor)
    except Exception:
        pass
    print(f"\n[SUCCESS] Anomaly retention verified: active points=0, historical anomalies={c_after['total_violations']}")


def test_deleted_slot_anomalies_purged_from_dashboard_and_radar(client, fac):
    """Deleting a slot must immediately exclude any anomalies for that slot from dashboard, radar API, and live WS feed."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    ws_js = (root / "frontend" / "src" / "hooks" / "useFacultySocket.js").read_text(encoding="utf-8")
    dash_js = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "DashboardPage.jsx").read_text(encoding="utf-8")
    anom_js = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "AnomaliesPage.jsx").read_text(encoding="utf-8")
    assert "status === 'DELETED'" in ws_js and "slot_id" in ws_js
    assert "activeSlotIds" in dash_js and "reloadRecent" in dash_js
    assert "activeSlotIds" in anom_js and "status === 'DELETED'" in anom_js

    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "DELRADAR01",
            "exam_title": "Deleted Slot Radar Cleanup Test",
            "subject_name": "Proctoring Cleanup",
            "faculty_in_charge": "Dr. Cleanup",
            "entry_password": "entry_del_test",
            "viva_password": "viva_del_test",
            "finish_password": "fin_del_test",
            "duration_mins": 60,
            "max_violations": 20,
            "auto_lock": True,
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]

    client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "DELRAD001", "full_name": "Deleted Radar Tester", "year": "3rd Year"},
    )
    client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": "DELRAD001", "full_name": "Deleted Radar Tester"},
    )
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/complete", headers=fac).status_code == 200

    # Insert an anomaly (or simulate a telemetry row) directly before deletion
    repo.insert(
        "security_telemetry",
        {
            "id": "tel-deleted-slot-01",
            "slot_id": slot_id,
            "roll_number": "DELRAD001",
            "event_type": "TAB_SWITCH",
            "severity": "HIGH",
            "points": 2,
            "source": "BROWSER",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
            "details": {"label": "Tab switched", "detail": "Orphan check"},
        },
    )

    pre_tel = client.get("/api/faculty/telemetry", headers=fac)
    assert pre_tel.status_code == 200
    assert any(t.get("slot_id") == slot_id for t in pre_tel.json()["telemetry"])

    del_res = client.delete(f"/api/faculty/slots/{slot_id}", headers=fac)
    assert del_res.status_code == 200, del_res.text

    post_tel = client.get("/api/faculty/telemetry", headers=fac)
    assert post_tel.status_code == 200
    assert not any(t.get("slot_id") == slot_id for t in post_tel.json()["telemetry"])
    dash_res = client.get("/api/faculty/dashboard", headers=fac)
    assert dash_res.status_code == 200
    assert not any(s.get("id") == slot_id for s in dash_res.json().get("live_slots", []))

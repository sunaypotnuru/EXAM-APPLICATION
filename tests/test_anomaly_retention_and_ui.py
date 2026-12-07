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

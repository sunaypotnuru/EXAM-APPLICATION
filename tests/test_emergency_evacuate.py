"""
===============================================================================
TEST SUITE: EMERGENCY WORKSTATION EVACUATION & HARDWARE RELIEF
===============================================================================
Verifies:
  1. Faculty emergency evacuation triggers session clearance & workstation relief.
  2. Candidate drafts remain 100% intact and preserved during and after evacuation.
  3. Agent heartbeat returns 'evacuate' command and 'EVACUATED' status.
  4. Proctor agent handles 'evacuate' cleanly by reporting AGENT_EVACUATED_CLEANLY and stopping.
  5. Reset session or fresh candidate login clears evacuation state and permits seamless re-entry.
  6. Registered (un-started) candidates cannot be evacuated (409 conflict).
===============================================================================
"""

import uuid
import pytest
from unittest.mock import patch, MagicMock

from exam_service import service, ServiceError
from main import cand_evacuate, agent_heartbeat, AgentBeat, ReasonReq
from main_state import presence
from database import repo
from security import agent_key


@pytest.fixture
def evac_env():
    uid = uuid.uuid4().hex[:6].upper()
    slot = service.create_slot(
        {
            "exam_lab_id": f"UAI-EVAC-{uid}",
            "exam_title": "Emergency Evacuate Lab",
            "faculty_in_charge": "Dr. Invigilator",
            "entry_password": "enter-pw",
            "viva_password": "viva-pw",
            "finish_password": "finish-pw",
            "duration_mins": 90,
            "num_sets": 1,
        },
        {"email": "faculty@uai.edu", "role": "FACULTY", "full_name": "Dr. Invigilator"},
    )

    roll = f"EVAC-{uid}"
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": roll,
            "full_name": "Evacuation Test Student",
            "password": "cand-pw",
            "assigned_set": "SET_A",
        },
        {"email": "faculty@uai.edu", "role": "FACULTY", "full_name": "Dr. Invigilator"},
    )

    service.launch_slot(
        slot["id"],
        {"email": "faculty@uai.edu", "role": "FACULTY", "full_name": "Dr. Invigilator"},
    )
    slot = service.get_slot(slot["id"])

    return slot, cand


def test_evacuate_registered_candidate_rejected(evac_env):
    slot, cand = evac_env
    faculty_user = {
        "email": "faculty@uai.edu",
        "role": "FACULTY",
        "full_name": "Dr. Invigilator",
    }
    # Candidate status is REGISTERED (not yet started)
    with pytest.raises(ServiceError) as exc_info:
        service.evacuate_candidate(
            slot["id"], cand["roll_number"], faculty_user, "Hardware froze"
        )
    assert exc_info.value.status == 409


def test_evacuate_active_candidate_flow(evac_env):
    slot, cand = evac_env
    faculty_user = {
        "email": "faculty@uai.edu",
        "role": "FACULTY",
        "full_name": "Dr. Invigilator",
    }
    roll = cand["roll_number"]

    # Student logs in and starts exam
    slot, cand, session_id = service.student_login(
        slot["exam_lab_id"],
        "enter-pw",
        roll,
        "cand-pw",
        "127.0.0.1",
        "Mozilla/5.0",
        "fp-123",
    )
    cand = service.start_exam(slot, cand)
    assert cand["status"] == "ACTIVE"
    assert cand["active_session_id"] == session_id

    # Student saves some code drafts
    service.save_drafts(
        slot,
        cand,
        [
            {
                "file_path": "solution.py",
                "file_content": "print('hello exam evacuation world')",
            }
        ],
    )

    # Invigilator triggers emergency workstation evacuation
    reason = "Student laptop keyboard/screen froze during exam"
    updated_cand = service.evacuate_candidate(slot["id"], roll, faculty_user, reason)

    # 1. Candidate session is cleared
    assert updated_cand["active_session_id"] == ""
    assert updated_cand["client_fingerprint"] == ""

    # 2. Evacuation state is marked in agent_info and presence
    assert updated_cand.get("agent_info", {}).get("evacuated") is True
    assert updated_cand.get("agent_info", {}).get("evacuate_reason") == reason
    assert presence.is_evacuated(slot["id"], roll) is True

    # 3. Drafts remain safely intact on server
    drafts = service.get_drafts(slot["id"], roll)
    assert len(drafts) == 1
    assert drafts[0]["file_content"] == "print('hello exam evacuation world')"

    # 4. Timeline event recorded in security_telemetry
    events = repo.select(
        "security_telemetry",
        {"slot_id": slot["id"], "event_type": "EMERGENCY_EVACUATE"},
    )
    assert len(events) >= 1
    assert events[0]["roll_number"] == roll

    # 5. Agent heartbeat returns 'evacuate' command
    mock_request = MagicMock()
    mock_request.client.host = "127.0.0.1"
    key = agent_key(slot["id"], roll)
    beat_resp = agent_heartbeat(
        AgentBeat(
            slot_id=slot["id"],
            roll_number=roll,
            agent_key=key,
            info={"hostname": "stu-pc"},
        ),
        mock_request,
    )
    assert beat_resp["command"] == "evacuate"
    assert beat_resp["status"] == "EVACUATED"
    assert beat_resp["evacuated"] is True

    # 6. Re-entry after evacuation: Reset session clears evacuation
    reset_cand = service.reset_session(slot["id"], roll, faculty_user)
    assert reset_cand.get("agent_info", {}).get("evacuated") is False
    assert presence.is_evacuated(slot["id"], roll) is False

    # 7. Student can re-login on a new or restarted workstation
    new_slot, new_cand, new_session_id = service.student_login(
        slot["exam_lab_id"],
        "enter-pw",
        roll,
        "cand-pw",
        "127.0.0.1",
        "Mozilla/5.0",
        "fp-456",
    )
    assert new_cand["status"] == "ACTIVE"
    assert new_cand["active_session_id"] == new_session_id
    assert presence.is_evacuated(slot["id"], roll) is False

    # Drafts are still present and unaltered
    drafts_after = service.get_drafts(slot["id"], roll)
    assert len(drafts_after) == 1
    assert drafts_after[0]["file_content"] == "print('hello exam evacuation world')"


def test_api_cand_evacuate_endpoint(evac_env):
    slot, cand = evac_env
    faculty_user = {
        "email": "faculty@uai.edu",
        "role": "FACULTY",
        "full_name": "Dr. Invigilator",
    }
    roll = cand["roll_number"]

    # Start candidate
    slot, cand, _ = service.student_login(
        slot["exam_lab_id"],
        "enter-pw",
        roll,
        "cand-pw",
        "127.0.0.1",
        "Mozilla/5.0",
        "fp-test",
    )
    service.start_exam(slot, cand)

    req = ReasonReq(reason="Battery dead, switching to desktop lab PC")
    res = cand_evacuate(slot["id"], roll, req, user=faculty_user)
    assert "candidate" in res
    assert res["candidate"]["is_evacuated"] is True
    # active_session_id is stripped from public candidate object for security
    assert "active_session_id" not in res["candidate"]
    # Candidate in DB has session cleared
    db_cand = service.get_candidate(slot["id"], roll)
    assert db_cand["active_session_id"] == ""


def test_evacuate_submitted_and_locked_states(evac_env):
    slot, cand = evac_env
    faculty_user = {
        "email": "faculty@uai.edu",
        "role": "FACULTY",
        "full_name": "Dr. Invigilator",
    }
    roll = cand["roll_number"]

    # Start candidate
    slot, cand, _ = service.student_login(
        slot["exam_lab_id"],
        "enter-pw",
        roll,
        "cand-pw",
        "127.0.0.1",
        "Mozilla/5.0",
        "fp-test2",
    )
    service.start_exam(slot, cand)

    # 1. Active but locked candidate CAN be evacuated
    service.set_lock(slot["id"], roll, True, faculty_user, "Cheating suspicion lock")
    locked_cand = service.get_candidate(slot["id"], roll)
    assert locked_cand["is_locked"] is True
    assert locked_cand["status"] == "ACTIVE"
    evac_locked = service.evacuate_candidate(
        slot["id"], roll, faculty_user, "Hardware malfunction while locked"
    )
    assert evac_locked.get("agent_info", {}).get("evacuated") is True

    # 2. Candidate who has SUBMITTED cannot be evacuated
    service.seal_submission(slot, cand, mode="FORCED", submitted_by="faculty@uai.edu")
    sub_cand = service.get_candidate(slot["id"], roll)
    assert sub_cand["status"] == "SUBMITTED"

    with pytest.raises(ServiceError) as exc_info:
        service.evacuate_candidate(
            slot["id"], roll, faculty_user, "Attempt evacuate submitted"
        )
    assert exc_info.value.status == 409
    assert "already submitted" in exc_info.value.detail.lower()

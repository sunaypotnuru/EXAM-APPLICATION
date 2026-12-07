"""
Test suite verifying that SupabaseBackend automatically adapts to unmigrated
remote databases where columns (e.g. assigned_invigilators, allow_code_completion, questions)
or tables (e.g. system_settings) do not yet exist in PostgREST schema cache.
"""

import pytest
from unittest.mock import MagicMock
from database import SupabaseBackend


def test_supabase_auto_adapts_to_missing_columns():
    backend = SupabaseBackend(
        rest_url="https://mock.supabase.co/rest/v1", key="mock-service-key"
    )

    # Mock httpx client response: first call returns PGRST204 for missing column 'assigned_invigilators',
    # second call succeeds with representation.
    mock_err_resp = MagicMock()
    mock_err_resp.status_code = 400
    mock_err_resp.text = '{"code":"PGRST204","message":"Could not find the \'assigned_invigilators\' column of \'exam_slots\' in the schema cache"}'

    mock_ok_resp = MagicMock()
    mock_ok_resp.status_code = 200
    mock_ok_resp.json.return_value = [{"id": "slot-123", "exam_title": "Test Slot"}]

    backend.client.request = MagicMock(side_effect=[mock_err_resp, mock_ok_resp])

    # Attempt to update assigned_invigilators
    updated = backend.update(
        "exam_slots",
        {"assigned_invigilators": ["proctor@uai.in"], "exam_title": "Test Slot"},
        where={"id": "slot-123"},
    )

    assert len(updated) == 1
    assert updated[0]["id"] == "slot-123"
    # The missing column was saved in local fallback cache and re-enriched
    assert updated[0]["assigned_invigilators"] == ["proctor@uai.in"]
    assert "assigned_invigilators" in backend._missing_columns.get("exam_slots", set())


def test_supabase_auto_adapts_to_missing_tables():
    backend = SupabaseBackend(
        rest_url="https://mock.supabase.co/rest/v1", key="mock-service-key"
    )

    mock_err_resp = MagicMock()
    mock_err_resp.status_code = 404
    mock_err_resp.text = '{"code":"PGRST205","message":"Could not find the table \'public.system_settings\' in the schema cache"}'

    backend.client.request = MagicMock(return_value=mock_err_resp)

    # Upsert into system_settings should not crash; it should fall back gracefully
    res = backend.upsert(
        "system_settings",
        [{"key": "portal_title", "value": "Custom University Exams"}],
        on_conflict="key",
    )
    assert len(res) == 1
    assert res[0]["value"] == "Custom University Exams"
    assert "system_settings" in backend._missing_tables

    # Select from system_settings should return the fallback data
    selected = backend.select("system_settings", where={"key": "portal_title"})
    assert len(selected) == 1
    assert selected[0]["value"] == "Custom University Exams"

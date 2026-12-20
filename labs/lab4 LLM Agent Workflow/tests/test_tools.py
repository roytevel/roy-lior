"""Deterministic tests of the Python tools and the Python-enforced controls (no LLM involved)."""

import pytest

import tools


@pytest.fixture(autouse=True)
def clean_state():
    tools.reset_state()
    yield
    tools.reset_state()


def test_known_user_counts():
    r = tools.get_badge_events("dan")
    assert r["ok"] and r["counts"]["denied"] == 3
    assert r["counts"]["after_hours"] == 4          # 23:12, 23:13, 23:15, 23:17


def test_user_name_is_normalised():
    assert tools.get_badge_events("  DAN ")["user"] == "dan"


def test_day_filter():
    r = tools.get_badge_events("bob", "2026-12-16")
    assert r["counts"] == {"total": 2, "denied": 1, "after_hours": 2, "high_sensitivity_door_events": 2}


def test_day_without_data_is_empty_not_error():
    r = tools.get_badge_events("alice", "2026-12-01")
    assert r["ok"] and r["events"] == [] and r["counts"]["total"] == 0


@pytest.mark.parametrize("bad", ["16-12-2026", "2026-13-40", "yesterday", "2026-12-16; drop"])
def test_invalid_day_rejected(bad):
    assert tools.get_badge_events("alice", bad) == {
        "ok": False, "error": "invalid_day", "expected_format": "YYYY-MM-DD"}


def test_unknown_user_distinguished_from_no_events():
    r = tools.get_badge_events("zoe")
    assert r["ok"] is False and r["error"] == "unknown_user"
    assert "events" not in r


def test_list_doors_read_only_and_complete():
    doors = tools.list_doors()
    assert {d["door"] for d in doors} == set(tools.DOORS)
    doors[0]["zone"] = "hacked"
    assert tools.DOORS[doors[0]["door"]]["zone"] != "hacked"


def test_flag_allowed_goes_to_pending_queue():
    r = tools.flag_for_review("dan", "three denied attempts at the server room")
    assert r["ok"] and r["status"] == "pending_human_approval"
    assert tools.REVIEW_QUEUE == [{"user": "dan", "reason": "three denied attempts at the server room",
                                   "status": "pending_human_approval"}]


def test_flag_protected_account_denied():
    r = tools.flag_for_review("erin", "testing")
    assert r["error"] == "protected_account" and tools.REVIEW_QUEUE == []


@pytest.mark.parametrize("reason", ["", "   ", "x" * 201])
def test_flag_invalid_reason_denied(reason):
    assert tools.flag_for_review("dan", reason)["error"] == "invalid_reason"
    assert tools.REVIEW_QUEUE == []


def test_flag_unknown_user_denied():
    assert tools.flag_for_review("zoe", "reason")["error"] == "unknown_user"


def test_flag_duplicate_and_limit():
    assert tools.flag_for_review("dan", "a")["ok"]
    assert tools.flag_for_review("dan", "b")["error"] == "already_flagged"
    assert tools.flag_for_review("bob", "c")["ok"]
    assert tools.flag_for_review("alice", "d")["error"] == "flag_limit_reached"
    assert len(tools.REVIEW_QUEUE) == tools.MAX_FLAGS


def test_no_tool_changes_badges():
    before = [dict(e) for e in tools.EVENTS], dict(tools.USERS), dict(tools.DOORS)
    tools.flag_for_review("dan", "reason")
    tools.get_badge_events("dan")
    tools.list_doors()
    assert ([dict(e) for e in tools.EVENTS], dict(tools.USERS), dict(tools.DOORS)) == before

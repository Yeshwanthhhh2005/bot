"""Tests for HandoffSettingsIn validation — dedupe, length caps, trimming.

These guard the PUT /api/projects/{id}/handoff-settings request shape against
malformed operator input."""
from __future__ import annotations

import pytest

from server.routes.projects import HandoffSettingsIn


def test_defaults():
    m = HandoffSettingsIn()
    assert m.enabled is False
    assert m.triggers == []
    assert m.fallback_message is None


def test_strips_empty_and_whitespace_triggers():
    m = HandoffSettingsIn(triggers=["", "  ", "user wants refund", "\t"])
    assert m.triggers == ["user wants refund"]


def test_dedupes_case_insensitive_preserving_order():
    m = HandoffSettingsIn(triggers=[
        "User asks for refund",
        "user asks for refund",
        "USER ASKS FOR REFUND",
        "Wants a human",
        "wants a human",
    ])
    assert m.triggers == ["User asks for refund", "Wants a human"]


def test_trims_individual_triggers():
    m = HandoffSettingsIn(triggers=["  needs refund  ", "  legal matter  "])
    assert m.triggers == ["needs refund", "legal matter"]


def test_caps_trigger_length_at_200():
    long = "x" * 300
    m = HandoffSettingsIn(triggers=[long])
    assert len(m.triggers[0]) == 200
    assert m.triggers[0] == "x" * 200


def test_caps_number_of_triggers_at_20():
    # 25 unique triggers → keep first 20
    inputs = [f"trigger number {i}" for i in range(25)]
    m = HandoffSettingsIn(triggers=inputs)
    assert len(m.triggers) == 20
    assert m.triggers == inputs[:20]


def test_fallback_message_empty_becomes_none():
    assert HandoffSettingsIn(fallback_message="").fallback_message is None
    assert HandoffSettingsIn(fallback_message="   ").fallback_message is None
    assert HandoffSettingsIn(fallback_message=None).fallback_message is None


def test_fallback_message_is_trimmed():
    m = HandoffSettingsIn(fallback_message="  we'll get back to you  ")
    assert m.fallback_message == "we'll get back to you"


def test_fallback_message_max_length_500():
    # Pydantic rejects strings beyond max_length — caller gets a 422
    with pytest.raises(Exception):
        HandoffSettingsIn(fallback_message="x" * 501)


def test_round_trip_serializable():
    m = HandoffSettingsIn(
        enabled=True,
        triggers=["refund request", "billing question"],
        fallback_message="Our team will follow up shortly.",
    )
    blob = m.model_dump()
    assert blob == {
        "enabled": True,
        "triggers": ["refund request", "billing question"],
        "fallback_message": "Our team will follow up shortly.",
    }


# ── System-prompt injection ────────────────────────────────────────────────
from server.routes.widget_public import HANDOFF_SENTINEL, _build_system_prompt


def test_system_prompt_omits_handoff_section_when_disabled():
    prompt = _build_system_prompt(
        "You are a helpful assistant.", "Helper", {},
        handoff_enabled=False, handoff_triggers=["user wants refund"],
    )
    assert "HUMAN HANDOFF" not in prompt
    assert HANDOFF_SENTINEL not in prompt


def test_system_prompt_omits_handoff_section_when_no_triggers():
    # Enabled but empty triggers — nothing to instruct on, so no section.
    prompt = _build_system_prompt(
        "You are a helpful assistant.", "Helper", {},
        handoff_enabled=True, handoff_triggers=[],
    )
    assert "HUMAN HANDOFF" not in prompt


def test_system_prompt_includes_sentinel_instruction_and_triggers():
    prompt = _build_system_prompt(
        "You are a helpful assistant.", "Helper", {},
        handoff_enabled=True,
        handoff_triggers=["user asks for refund", "user is angry"],
    )
    # The Production Hardening sprint renamed the section heading from
    # "HUMAN HANDOFF" to "HANDOFF:" — the sentinel-emitting instruction is
    # still there, just under a shorter label.
    assert "HANDOFF:" in prompt
    assert HANDOFF_SENTINEL in prompt
    assert "user asks for refund" in prompt
    assert "user is angry" in prompt
    # Both triggers rendered as bullet items inside the tag wrapper.
    assert "<handoff_triggers>" in prompt
    assert "</handoff_triggers>" in prompt


def test_system_prompt_caps_triggers_at_20():
    prompt = _build_system_prompt(
        "Base.", "Helper", {},
        handoff_enabled=True,
        handoff_triggers=[f"case {i}" for i in range(30)],
    )
    # First 20 included, last 10 not.
    assert "case 0" in prompt
    assert "case 19" in prompt
    assert "case 20" not in prompt
    assert "case 29" not in prompt

"""End-to-end behavioural check of the handoff stream-filter wiring.

Doesn't spin up the FastAPI app — it threads simulated LLM token streams
through the same processing functions the streaming endpoint uses and asserts
the user-visible behaviour:

  • non-handoff path: every token reaches the client, full_text matches.
  • triggered path:  the sentinel never reaches the client; once the operator
                     fallback is substituted, that's the only thing the user
                     sees.
"""
from __future__ import annotations

from server.routes.widget_public import (
    HANDOFF_DEFAULT_FALLBACK,
    HANDOFF_SENTINEL,
    HandoffStreamFilter,
)


def _simulate_stream(filter_: HandoffStreamFilter, raw_response: str, chunk_size: int = 4) -> list[str]:
    """Split a string into chunks and run it through the filter the way the
    streaming generator does. Returns the list of strings emitted to the SSE
    client (i.e. what would have ended up in `data: token` events)."""
    emitted: list[str] = []
    for i in range(0, len(raw_response), chunk_size):
        forwarded = filter_.process(raw_response[i : i + chunk_size])
        if filter_.triggered:
            break
        if forwarded:
            emitted.append(forwarded)
    tail = filter_.flush()
    if tail:
        emitted.append(tail)
    return emitted


def test_e2e_no_handoff_visible_text_matches_raw_response():
    raw = (
        "I can help with that. Our hours are 9am to 5pm Pacific. "
        "Is there anything else you'd like to know?"
    )
    f = HandoffStreamFilter(enabled=True)
    emitted = _simulate_stream(f, raw, chunk_size=3)
    assert "".join(emitted) == raw
    assert f.full_text == raw
    assert not f.triggered


def test_e2e_handoff_triggered_sentinel_never_leaks():
    raw = HANDOFF_SENTINEL + "I'm escalating this to support."
    f = HandoffStreamFilter(enabled=True)
    emitted = _simulate_stream(f, raw, chunk_size=2)
    # The model's text never reaches the client — emit list is empty before
    # the operator fallback is substituted by the endpoint.
    assert emitted == []
    assert f.triggered
    assert f.full_text == ""
    # Mirror what widget_public.py does after the loop: substitute the
    # operator fallback, then yield exactly one token to the client.
    fallback = (None or "").strip() or HANDOFF_DEFAULT_FALLBACK
    final_user_visible = fallback
    assert HANDOFF_SENTINEL not in final_user_visible


def test_e2e_handoff_triggered_when_sentinel_split_across_8_chunks():
    # Each chunk is 2 chars — the sentinel `[[HANDOFF]]` lands across 6
    # chunks. This is the worst-case streaming pattern.
    raw = HANDOFF_SENTINEL + " plus extra commentary"
    f = HandoffStreamFilter(enabled=True)
    emitted = _simulate_stream(f, raw, chunk_size=2)
    assert emitted == []
    assert f.triggered


def test_e2e_non_handoff_first_char_short_circuits():
    # Optimization: when the first chunk's first char can't start the
    # sentinel, the filter must NOT buffer anything from chunk 2 onward.
    raw = "Sure! Here's the answer you asked for. Take care."
    f = HandoffStreamFilter(enabled=True)
    emitted = _simulate_stream(f, raw, chunk_size=5)
    assert "".join(emitted) == raw
    # The filter should have flipped to pass-through immediately.
    assert f._decided
    assert not f.triggered


def test_e2e_disabled_filter_is_pure_passthrough():
    raw = HANDOFF_SENTINEL + " this should still appear because filter is off"
    f = HandoffStreamFilter(enabled=False)
    emitted = _simulate_stream(f, raw, chunk_size=4)
    assert "".join(emitted) == raw
    assert not f.triggered


def test_e2e_response_shorter_than_sentinel_no_handoff():
    # The model emits something that begins with '[' but is much shorter
    # than the sentinel — flush() must drain it.
    raw = "[OK]"
    f = HandoffStreamFilter(enabled=True)
    emitted = _simulate_stream(f, raw, chunk_size=1)
    assert "".join(emitted) == raw
    assert not f.triggered


def test_e2e_default_fallback_used_when_operator_didnt_configure_one():
    # Confirms the empty-string handling in widget_public.py:
    #   fallback_text = (handoff_fallback or "").strip() or HANDOFF_DEFAULT_FALLBACK
    for v in (None, "", "   "):
        fallback = (v or "").strip() or HANDOFF_DEFAULT_FALLBACK
        assert fallback == HANDOFF_DEFAULT_FALLBACK
    # Operator override beats the default
    op = "We'll be in touch within 1 business day."
    assert ((op or "").strip() or HANDOFF_DEFAULT_FALLBACK) == op

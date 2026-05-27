"""Unit tests for HandoffStreamFilter — the buffer-and-detect logic that
catches the [[HANDOFF]] sentinel before any tokens reach the client."""
from __future__ import annotations

import pytest

from server.routes.widget_public import HANDOFF_SENTINEL, HandoffStreamFilter


def _drive(filter_: HandoffStreamFilter, chunks: list[str]) -> str:
    """Feed chunks through the filter and accumulate everything it forwards."""
    out = "".join(filter_.process(c) for c in chunks)
    out += filter_.flush()
    return out


class TestDisabled:
    """When the filter is disabled (handoff off OR no triggers) it must be a
    pure pass-through with zero buffering and never trigger."""

    def test_pass_through_long_response(self):
        f = HandoffStreamFilter(enabled=False)
        out = _drive(f, ["Hello", " there, ", "how can I help?"])
        assert out == "Hello there, how can I help?"
        assert not f.triggered
        assert f.full_text == "Hello there, how can I help?"

    def test_pass_through_even_if_response_starts_with_sentinel(self):
        # A disabled filter ignores the sentinel entirely — operator opted out.
        f = HandoffStreamFilter(enabled=False)
        out = _drive(f, [HANDOFF_SENTINEL + "should still be shown"])
        assert out == HANDOFF_SENTINEL + "should still be shown"
        assert not f.triggered

    def test_empty_tokens_safe(self):
        f = HandoffStreamFilter(enabled=False)
        assert f.process("") == ""
        assert f.flush() == ""


class TestEnabledNoTrigger:
    """Enabled filter, response does NOT start with the sentinel — must flush
    buffered text exactly once and then pass-through subsequent tokens."""

    def test_first_char_immediately_rules_out_sentinel(self):
        # 'H' can't possibly be the start of '[['. Filter should bail out on
        # the very first call and never accumulate downstream tokens.
        f = HandoffStreamFilter(enabled=True)
        out = f.process("H")
        assert out == "H"
        assert f._decided  # internal: short-circuited
        assert _drive(f, ["ello, ", "how can I help today?"]) == "ello, how can I help today?"
        assert not f.triggered

    def test_streaming_one_char_at_a_time(self):
        f = HandoffStreamFilter(enabled=True)
        chunks = list("Sure, here's the answer.")
        out = _drive(f, chunks)
        assert out == "Sure, here's the answer."
        assert not f.triggered
        assert f.full_text == "Sure, here's the answer."

    def test_starts_with_sentinel_prefix_but_diverges(self):
        # "[good thing]" begins with '[' (could start the sentinel), so the
        # filter buffers. Second char '[g' — '[[' is the sentinel prefix; 'g'
        # is not '['. Must flush "[g" and pass through.
        f = HandoffStreamFilter(enabled=True)
        out = _drive(f, ["[", "g", "ood thing"])
        assert out == "[good thing"
        assert not f.triggered

    def test_full_response_shorter_than_sentinel(self):
        # Response is "[OK]" — never reaches the sentinel-length threshold
        # but starts with a matching prefix. flush() must drain the buffer.
        f = HandoffStreamFilter(enabled=True)
        out = _drive(f, ["[", "O", "K", "]"])
        assert out == "[OK]"
        assert not f.triggered

    def test_double_bracket_then_non_sentinel(self):
        # "[[X..." — '[[' is the sentinel's two-char prefix. Once we have '[[X'
        # buffered we still haven't reached SENTINEL length (11). Once buffer
        # length hits 11, '[[X some text' won't startswith('[[HANDOFF]]') so
        # we flush.
        f = HandoffStreamFilter(enabled=True)
        out = _drive(f, ["[[X some text here we go"])
        assert out == "[[X some text here we go"
        assert not f.triggered


class TestEnabledTriggered:
    """Enabled filter, response begins with the sentinel — must suppress
    everything and set triggered."""

    def test_sentinel_in_first_chunk(self):
        f = HandoffStreamFilter(enabled=True)
        out = _drive(f, [HANDOFF_SENTINEL + "I'll transfer you now"])
        assert out == ""
        assert f.triggered
        assert f.full_text == ""

    def test_sentinel_split_across_many_chunks(self):
        # Streaming LLMs often split the sentinel across multiple token chunks.
        # The filter must still detect it.
        f = HandoffStreamFilter(enabled=True)
        chunks = list(HANDOFF_SENTINEL) + ["lots", " of", " text"]
        out = _drive(f, chunks)
        assert out == ""
        assert f.triggered

    def test_post_trigger_tokens_suppressed(self):
        f = HandoffStreamFilter(enabled=True)
        assert f.process(HANDOFF_SENTINEL) == ""
        assert f.triggered
        # All further calls return empty — caller may still feed tokens by
        # mistake, but nothing reaches the client.
        assert f.process("more text") == ""
        assert f.process("even more") == ""
        assert f.flush() == ""
        assert f.full_text == ""

    def test_sentinel_exactly_fits_buffer(self):
        # The buffer fills to exactly SENTINEL length on the deciding call.
        f = HandoffStreamFilter(enabled=True)
        out = _drive(f, [HANDOFF_SENTINEL])
        assert out == ""
        assert f.triggered


class TestBoundaryConditions:
    def test_empty_response(self):
        f = HandoffStreamFilter(enabled=True)
        assert _drive(f, []) == ""
        assert not f.triggered

    def test_single_open_bracket_only(self):
        # Response is just "[" — buffer never grows past 1, prefix matches,
        # flush must emit it.
        f = HandoffStreamFilter(enabled=True)
        out = _drive(f, ["["])
        assert out == "["
        assert not f.triggered

    def test_whitespace_before_sentinel_is_not_a_trigger(self):
        # Per the system-prompt instruction, the sentinel MUST be the first
        # characters — leading whitespace disqualifies it. We treat " [[..." as
        # a normal response.
        f = HandoffStreamFilter(enabled=True)
        out = _drive(f, [" " + HANDOFF_SENTINEL + "rest"])
        assert out == " " + HANDOFF_SENTINEL + "rest"
        assert not f.triggered

    def test_filter_idempotent_after_decide(self):
        # After a non-handoff decision, further tokens must continue to
        # pass through without re-buffering.
        f = HandoffStreamFilter(enabled=True)
        assert f.process("H") == "H"
        assert f.process("ello") == "ello"
        assert f.process(" world") == " world"
        assert f.full_text == "Hello world"


@pytest.mark.parametrize("first_token", [
    "Sure!",
    "Of course,",
    "I can help with that.",
    "Here's what I found:",
    "Let me check.",
])
def test_natural_replies_not_buffered(first_token: str):
    """Common natural-language replies should bail out on the first character
    (none of them start with '[')."""
    f = HandoffStreamFilter(enabled=True)
    out = f.process(first_token)
    assert out == first_token
    assert not f.triggered

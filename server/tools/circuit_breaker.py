"""
In-memory circuit breaker for outbound HTTP tool calls.

Keyed by (project_id, tool_id).  States:

  CLOSED   — normal operation; calls pass through.
  OPEN     — circuit tripped; calls return immediately with "circuit_open".
             Transitions to HALF_OPEN after _RESET_SECS.
  HALF_OPEN — one probe call is allowed.  Success → CLOSED; failure → OPEN.

Thresholds:
  Window  : last _WINDOW_SECS seconds (60 s) of the last _MAX_HISTORY entries.
  Failures: >= _FAILURE_THRESHOLD (5) failures in that window → OPEN.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Tuple

_WINDOW_SECS       = 60.0
_RESET_SECS        = 60.0
_MAX_HISTORY       = 20
_FAILURE_THRESHOLD = 5

_Key = Tuple[str, str]


@dataclass
class _Execution:
    ts: float
    ok: bool


@dataclass
class _BreakerState:
    history: Deque[_Execution] = field(
        default_factory=lambda: deque(maxlen=_MAX_HISTORY)
    )
    opened_at: float | None = None
    probe_sent: bool = False

    def _compute_state(self, now: float) -> str:
        if self.opened_at is None:
            return "closed"
        if now - self.opened_at >= _RESET_SECS:
            return "half_open"
        return "open"


# Module-level registry — process-wide singleton, reset on restart.
_registry: dict[_Key, _BreakerState] = {}


def _get(project_id: object, tool_id: object) -> _BreakerState:
    key: _Key = (str(project_id), str(tool_id))
    if key not in _registry:
        _registry[key] = _BreakerState()
    return _registry[key]


# ── Public API ─────────────────────────────────────────────────────────────────

def get_state(project_id: object, tool_id: object) -> str:
    """Return 'closed', 'open', or 'half_open'."""
    return _get(project_id, tool_id)._compute_state(time.monotonic())


def is_open(project_id: object, tool_id: object) -> bool:
    """
    Return True if the call should be blocked (circuit open or half-open probe
    already in flight).  Side-effect: sets probe_sent when transitioning from
    OPEN → HALF_OPEN so exactly one probe is allowed through.
    """
    state = _get(project_id, tool_id)
    now = time.monotonic()
    cs = state._compute_state(now)

    if cs == "closed":
        return False
    if cs == "open":
        return True
    # half_open: allow exactly one probe
    if state.probe_sent:
        return True  # probe already in flight; block others
    state.probe_sent = True
    return False  # let this call through as the probe


def record(project_id: object, tool_id: object, *, success: bool) -> None:
    """
    Record the outcome of one execution and update the circuit state.

    Must be called after every completed call (success or failure).
    Do NOT call after a blocked "circuit_open" return — that was not a real
    upstream call.
    """
    state = _get(project_id, tool_id)
    now = time.monotonic()
    state.history.append(_Execution(ts=now, ok=success))

    cs = state._compute_state(now)

    if cs == "half_open":
        if success:
            state.opened_at = None
            state.probe_sent = False
        else:
            state.opened_at = now
            state.probe_sent = False
        return

    if cs == "closed":
        cutoff = now - _WINDOW_SECS
        recent_failures = sum(
            1 for e in state.history if e.ts >= cutoff and not e.ok
        )
        if recent_failures >= _FAILURE_THRESHOLD:
            state.opened_at = now
            state.probe_sent = False


def reset(project_id: object, tool_id: object) -> None:
    """Force-close a circuit (useful in tests and manual operator actions)."""
    key: _Key = (str(project_id), str(tool_id))
    _registry.pop(key, None)

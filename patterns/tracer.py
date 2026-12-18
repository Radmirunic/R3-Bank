"""PatternTrace — records which design pattern did what during one request.

The trace is returned by the API (field ``trace``) and drawn by the
"Pattern Inspector" in the UI, so the defense can show the 12 patterns
working on a real operation instead of on slides.
"""

from __future__ import annotations

import time
from contextvars import ContextVar
from typing import Any

_current: ContextVar[list[dict[str, Any]] | None] = ContextVar("pattern_trace", default=None)


class PatternTrace:
    @staticmethod
    def start() -> None:
        _current.set([])

    @staticmethod
    def record(pattern: str, actor: str, detail: str, once: bool = False) -> None:
        steps = _current.get()
        if steps is None:
            steps = []
            _current.set(steps)
        if once and any(s["pattern"] == pattern and s["actor"] == actor for s in steps):
            return
        steps.append(
            {
                "step": len(steps) + 1,
                "pattern": pattern,
                "actor": actor,
                "detail": detail,
                "t": round(time.perf_counter() * 1000, 2),
            }
        )

    @staticmethod
    def dump() -> list[dict[str, Any]]:
        steps = list(_current.get() or [])
        if steps:
            t0 = steps[0]["t"]
            for s in steps:
                s["ms"] = round(s["t"] - t0, 2)
        return steps

    @staticmethod
    def patterns_used() -> list[str]:
        seen: list[str] = []
        for s in _current.get() or []:
            if s["pattern"] not in seen:
                seen.append(s["pattern"])
        return seen

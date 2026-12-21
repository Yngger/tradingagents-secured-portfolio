"""Thread-safe in-process counters exposed on the authenticated /metrics route."""

from __future__ import annotations

import threading
from collections import Counter

_PREFIX = "tradingagents_api_"


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: Counter[str] = Counter()

    def inc(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self._counters[name] += amount

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self._counters.items()))

    def render_prometheus(self) -> str:
        lines = []
        for name, value in self.snapshot().items():
            metric = f"{_PREFIX}{name}"
            lines.append(f"# TYPE {metric} counter")
            lines.append(f"{metric} {value}")
        return "\n".join(lines) + "\n"

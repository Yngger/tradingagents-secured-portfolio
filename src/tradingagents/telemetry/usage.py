"""Per-call LLM token metering exposed programmatically at the end of a run.

``UsageMeter`` is a LangChain callback handler. It records one ``UsageRecord``
per LLM call (input, output, total tokens) and attributes the call to an agent
when callback metadata/tags identify one (LangGraph sets ``langgraph_node`` in
callback metadata). ``usage_summary`` aggregates records per agent and verifies
that the aggregate equals the sum of per-call records.

The meter is always attached by ``TradingAgentsGraph``; the summary is exposed
as ``final_state["usage"]`` and returned through the API job result.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class UsageRecord:
    call_index: int
    agent: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    error: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "call_index": self.call_index,
            "agent": self.agent,
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "error": self.error,
        }


def _int(value: Any) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return number if number >= 0 else 0


def _agent_from(metadata: dict | None, tags: list | None) -> str:
    meta = metadata or {}
    node = meta.get("langgraph_node")
    if isinstance(node, str) and node.strip():
        node = node.strip()
        if node not in {"agent", "tools"}:
            return node
        # Analyst nodes run inside a subgraph whose inner node is named
        # "agent"/"tools". The checkpoint namespace's outer segment carries the
        # analyst's name, e.g. "Fundamentals Analyst:<uuid>|agent:<uuid>".
        namespace = meta.get("langgraph_checkpoint_ns")
        if isinstance(namespace, str) and namespace.strip():
            outer = namespace.split("|", 1)[0].split(":", 1)[0].strip()
            if outer and outer not in {"agent", "tools"}:
                return outer
        return node
    for key in ("agent", "agent_name", "node"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for tag in tags or []:
        if isinstance(tag, str) and tag.strip():
            return tag.strip()
    return "unknown"


def _model_from(serialized: dict | None, metadata: dict | None) -> str:
    meta = metadata or {}
    for key in ("ls_model_name", "model_name", "model"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    serialized = serialized or {}
    for key in ("name", "model_name"):
        value = serialized.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    kwargs = serialized.get("kwargs") if isinstance(serialized.get("kwargs"), dict) else {}
    for key in ("model", "model_name"):
        value = kwargs.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "unknown"


def usage_summary(records: list[UsageRecord]) -> dict[str, Any]:
    """Aggregate per-call records; totals always equal the sum of records."""
    by_agent: dict[str, dict[str, int]] = {}
    input_tokens = output_tokens = 0
    for record in records:
        input_tokens += record.input_tokens
        output_tokens += record.output_tokens
        bucket = by_agent.setdefault(
            record.agent,
            {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        )
        bucket["calls"] += 1
        bucket["input_tokens"] += record.input_tokens
        bucket["output_tokens"] += record.output_tokens
        bucket["total_tokens"] += record.total_tokens
    return {
        "calls": len(records),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "by_agent": dict(sorted(by_agent.items())),
        "per_call": [record.as_dict() for record in records],
    }


try:  # pragma: no cover - exercised with langchain installed in the suite
    from langchain_core.callbacks import BaseCallbackHandler
except Exception:  # pragma: no cover

    class BaseCallbackHandler:  # type: ignore[no-redef]
        """Minimal fallback when langchain_core is unavailable."""


class UsageMeter(BaseCallbackHandler):
    """Thread-safe callback handler recording every LLM call's token usage."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._records: list[UsageRecord] = []
        self._pending: dict[str, tuple[str, str]] = {}
        self._anonymous_pending: int = 0

    def reset(self) -> None:
        with self._lock:
            self._records = []
            self._pending = {}
            self._anonymous_pending = 0

    def _run_key(self, run_id: Any, kwargs: dict) -> str:
        value = kwargs.get("run_id", run_id)
        return str(value) if value is not None else ""

    def on_chat_model_start(self, serialized, messages, **kwargs) -> None:
        self._remember_start(serialized, kwargs)

    def on_llm_start(self, serialized, prompts, **kwargs) -> None:
        self._remember_start(serialized, kwargs)

    def _remember_start(self, serialized, kwargs: dict) -> None:
        key = self._run_key(None, kwargs)
        agent = _agent_from(kwargs.get("metadata"), kwargs.get("tags"))
        model = _model_from(serialized, kwargs.get("metadata"))
        with self._lock:
            if key:
                self._pending[key] = (agent, model)
            else:
                self._anonymous_pending += 1
                self._pending[f"__anon_{self._anonymous_pending}"] = (agent, model)

    def _usage_from(self, response: Any) -> tuple[int, int]:
        generations = getattr(response, "generations", None)
        try:
            generation = generations[0][0]
        except (IndexError, TypeError):
            generation = None
        message = getattr(generation, "message", None)
        usage = getattr(message, "usage_metadata", None) if message is not None else None
        if isinstance(usage, dict):
            return _int(usage.get("input_tokens")), _int(usage.get("output_tokens"))
        llm_output = getattr(response, "llm_output", None)
        if isinstance(llm_output, dict):
            token_usage = llm_output.get("token_usage") or llm_output.get("usage")
            if isinstance(token_usage, dict):
                return (
                    _int(token_usage.get("prompt_tokens", token_usage.get("input_tokens"))),
                    _int(token_usage.get("completion_tokens", token_usage.get("output_tokens"))),
                )
        return 0, 0

    def on_llm_end(self, response, **kwargs) -> None:
        key = self._run_key(None, kwargs)
        input_tokens, output_tokens = self._usage_from(response)
        with self._lock:
            pending = self._pending.pop(key, None) if key else self._pop_any_pending()
            pending_agent, pending_model = pending or ("unknown", "unknown")
            self._records.append(
                UsageRecord(
                    call_index=len(self._records) + 1,
                    agent=pending_agent if isinstance(pending_agent, str) else "unknown",
                    model=pending_model if isinstance(pending_model, str) else "unknown",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=input_tokens + output_tokens,
                    error=False,
                )
            )

    def on_llm_error(self, error, **kwargs) -> None:
        key = self._run_key(None, kwargs)
        with self._lock:
            pending = self._pending.pop(key, None) if key else self._pop_any_pending()
            pending_agent, pending_model = pending or ("unknown", "unknown")
            self._records.append(
                UsageRecord(
                    call_index=len(self._records) + 1,
                    agent=pending_agent,
                    model=pending_model,
                    input_tokens=0,
                    output_tokens=0,
                    total_tokens=0,
                    error=True,
                )
            )

    def _pop_any_pending(self) -> tuple[str, str] | None:
        if not self._pending:
            return None
        first_key = next(iter(self._pending))
        return self._pending.pop(first_key)

    def records(self) -> list[UsageRecord]:
        with self._lock:
            return list(self._records)

    def summary(self) -> dict[str, Any]:
        return usage_summary(self.records())

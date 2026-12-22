"""FR-03/FR-04 tests: cost levers and programmatic per-call token metering."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from tradingagents.default_config import build_default_config
from tradingagents.telemetry.usage import UsageMeter, UsageRecord, usage_summary


def _response(input_tokens=0, output_tokens=0, *, use_message=True, llm_output=None):
    usage = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    message = SimpleNamespace(usage_metadata=usage if use_message else None)
    generation = SimpleNamespace(message=message)
    return SimpleNamespace(generations=[[generation]], llm_output=llm_output)


# --- FR-03 cost levers -----------------------------------------------------


def test_default_cost_levers_are_8_8_3():
    config = build_default_config()
    assert config["max_tool_rounds"] == 8
    assert config["news_article_limit"] == 8
    assert len(config["global_news_queries"]) == 3
    assert config["global_news_article_limit"] == 10
    assert config["max_debate_rounds"] == 1


def test_cost_levers_are_environment_overridable(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_MAX_TOOL_ROUNDS", "5")
    monkeypatch.setenv("TRADINGAGENTS_NEWS_ARTICLE_LIMIT", "6")
    monkeypatch.setenv("TRADINGAGENTS_GLOBAL_NEWS_ARTICLE_LIMIT", "7")
    config = build_default_config()
    assert config["max_tool_rounds"] == 5
    assert config["news_article_limit"] == 6
    assert config["global_news_article_limit"] == 7


def test_data_vendor_categories_can_be_overridden_from_environment(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_CORE_STOCK_APIS", "alpha_vantage")
    monkeypatch.setenv("TRADINGAGENTS_TECHNICAL_INDICATORS", " alpha_vantage ")
    monkeypatch.setenv("TRADINGAGENTS_NEWS_DATA", "alpha_vantage")
    monkeypatch.setenv("TRADINGAGENTS_FUNDAMENTAL_DATA", "")
    config = build_default_config()
    assert config["data_vendors"]["core_stock_apis"] == "alpha_vantage"
    assert config["data_vendors"]["technical_indicators"] == "alpha_vantage"
    assert config["data_vendors"]["news_data"] == "alpha_vantage"
    assert config["data_vendors"]["fundamental_data"] == "sec_edgar,yfinance"
    assert config["data_vendors"]["macro_data"] == "fred"


def test_invalid_cost_lever_env_fails_loudly(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_MAX_TOOL_ROUNDS", "not-a-number")
    with pytest.raises(ValueError):
        build_default_config()


# --- FR-04 token metering --------------------------------------------------


def test_meter_records_per_call_tokens_and_agent_attribution():
    meter = UsageMeter()
    meter.on_chat_model_start(
        {},
        [],
        run_id="r1",
        metadata={"langgraph_node": "Market Analyst", "ls_model_name": "deepseek-chat"},
        tags=[],
    )
    meter.on_llm_end(_response(100, 20), run_id="r1")

    meter.on_llm_start({"name": "fallback-model"}, [], run_id="r2", tags=["Bull Researcher"])
    meter.on_llm_end(_response(50, 10), run_id="r2")

    summary = meter.summary()
    assert summary["calls"] == 2
    assert summary["input_tokens"] == 150
    assert summary["output_tokens"] == 30
    assert summary["total_tokens"] == 180
    assert summary["by_agent"]["Market Analyst"] == {
        "calls": 1, "input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
    }
    assert summary["by_agent"]["Bull Researcher"]["total_tokens"] == 60
    assert [record["call_index"] for record in summary["per_call"]] == [1, 2]
    assert summary["per_call"][0]["model"] == "deepseek-chat"
    assert summary["per_call"][1]["model"] == "fallback-model"


def test_aggregate_equals_sum_of_per_call_records():
    meter = UsageMeter()
    for index in range(5):
        meter.on_chat_model_start({}, [], run_id=f"r{index}", metadata={"agent": f"agent-{index % 2}"})
        meter.on_llm_end(_response(10 * (index + 1), index), run_id=f"r{index}")
    summary = meter.summary()
    per_call = summary["per_call"]
    assert summary["input_tokens"] == sum(record["input_tokens"] for record in per_call)
    assert summary["output_tokens"] == sum(record["output_tokens"] for record in per_call)
    assert summary["total_tokens"] == sum(record["total_tokens"] for record in per_call)
    assert (summary["total_tokens"] - sum(record["total_tokens"] for record in per_call)) == 0
    assert sum(bucket["total_tokens"] for bucket in summary["by_agent"].values()) == summary["total_tokens"]


def test_meter_reads_llm_output_usage_fallback():
    meter = UsageMeter()
    meter.on_llm_start({}, [], run_id="r1", metadata={"agent": "Trader"})
    response = _response(
        use_message=False,
        llm_output={"token_usage": {"prompt_tokens": 40, "completion_tokens": 5}},
    )
    meter.on_llm_end(response, run_id="r1")
    record = meter.summary()["per_call"][0]
    assert record["input_tokens"] == 40
    assert record["output_tokens"] == 5
    assert record["total_tokens"] == 45


def test_missing_usage_is_recorded_as_zero_not_dropped():
    meter = UsageMeter()
    meter.on_chat_model_start({}, [], run_id="r1")
    meter.on_llm_end(SimpleNamespace(generations=[], llm_output=None), run_id="r1")
    summary = meter.summary()
    assert summary["calls"] == 1
    assert summary["total_tokens"] == 0
    assert summary["by_agent"]["unknown"]["calls"] == 1


def test_failed_llm_call_is_recorded_with_error_flag():
    meter = UsageMeter()
    meter.on_llm_start({}, [], run_id="r1", metadata={"agent": "News Analyst"})
    meter.on_llm_error(RuntimeError("boom"), run_id="r1")
    record = meter.summary()["per_call"][0]
    assert record["agent"] == "News Analyst"
    assert record["error"] is True
    assert record["total_tokens"] == 0


def test_missing_run_id_is_handled_anonymously():
    meter = UsageMeter()
    meter.on_llm_start({}, [], metadata={"agent": "Trader"})
    meter.on_llm_end(_response(3, 4))
    summary = meter.summary()
    assert summary["calls"] == 1
    assert summary["total_tokens"] == 7
    assert summary["by_agent"]["Trader"]["calls"] == 1


def test_reset_clears_records():
    meter = UsageMeter()
    meter.on_llm_start({}, [], run_id="r1")
    meter.on_llm_end(_response(10, 1), run_id="r1")
    assert meter.summary()["calls"] == 1
    meter.reset()
    assert meter.summary()["calls"] == 0
    assert meter.summary()["total_tokens"] == 0


def test_analyst_subgraph_inner_node_is_attributed_to_the_analyst():
    meter = UsageMeter()
    meter.on_chat_model_start(
        {},
        [],
        run_id="r1",
        metadata={
            "langgraph_node": "agent",
            "langgraph_checkpoint_ns": "Fundamentals Analyst:uuid-1|agent:uuid-2",
        },
    )
    meter.on_llm_end(_response(80, 20), run_id="r1")
    meter.on_chat_model_start(
        {},
        [],
        run_id="r2",
        metadata={"langgraph_node": "agent", "langgraph_checkpoint_ns": "agent:uuid-3"},
    )
    meter.on_llm_end(_response(5, 5), run_id="r2")
    summary = meter.summary()
    assert summary["by_agent"]["Fundamentals Analyst"]["calls"] == 1
    assert summary["by_agent"]["agent"]["calls"] == 1


def test_meter_is_thread_safe_for_parallel_analysts():
    meter = UsageMeter()

    def worker(name: str) -> None:
        for index in range(25):
            run_id = f"{name}-{index}"
            meter.on_chat_model_start(
                {}, [], run_id=run_id, metadata={"langgraph_node": name}
            )
            meter.on_llm_end(_response(2, 1), run_id=run_id)

    threads = [threading.Thread(target=worker, args=(f"analyst-{i}",)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    summary = meter.summary()
    assert summary["calls"] == 200
    assert summary["total_tokens"] == 600
    assert len(summary["by_agent"]) == 8
    assert sorted(record["call_index"] for record in summary["per_call"]) == list(range(1, 201))


def test_invalid_token_counts_are_coerced_to_zero():
    meter = UsageMeter()
    meter.on_llm_start({}, [], run_id="r1")
    response = _response(use_message=False, llm_output={"token_usage": {"prompt_tokens": "bad", "completion_tokens": -5}})
    meter.on_llm_end(response, run_id="r1")
    assert meter.summary()["total_tokens"] == 0


def test_usage_summary_empty_and_record_serialisation():
    empty = usage_summary([])
    assert empty["calls"] == 0 and empty["total_tokens"] == 0 and empty["per_call"] == []
    record = UsageRecord(1, "agent", "model", 2, 3, 5)
    assert record.as_dict()["total_tokens"] == 5

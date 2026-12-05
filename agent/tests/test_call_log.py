import json
from types import SimpleNamespace

from livekit.agents.llm import ChatMessage
from livekit.agents.metrics import LLMMetrics, STTMetrics, TTSMetrics
from livekit.agents.metrics.base import Metadata

from nego_agent.call_log import CallLog, estimate_cost, prompt_hash

PRICING = {
    "llm": {"gpt-x": {"input_per_1m": 2.0, "cached_input_per_1m": 0.5, "output_per_1m": 8.0}},
    "stt": {"nova-3": {"per_minute": 0.006}},
    "tts": {"tts-x": {"per_1m_chars": 15.0}},
}


def read(log: CallLog) -> list[dict]:
    return [json.loads(line) for line in log.events_path.read_text().splitlines()]


def test_estimate_cost():
    assert estimate_cost(PRICING, "llm", "gpt-x", {"prompt_tokens": 1_000_000, "prompt_cached_tokens": 0, "completion_tokens": 0}) == 2.0
    assert estimate_cost(PRICING, "llm", "gpt-x", {"prompt_tokens": 1_000_000, "prompt_cached_tokens": 1_000_000, "completion_tokens": 1_000_000}) == 8.5
    assert abs(estimate_cost(PRICING, "stt", "nova-3", {"audio_duration": 120}) - 0.012) < 1e-12
    assert estimate_cost(PRICING, "tts", "tts-x", {"characters_count": 1000}) == 0.015
    assert estimate_cost(PRICING, "llm", "unknown", {}) is None
    assert estimate_cost({}, "llm", "gpt-x", {}) is None


def test_model_calls_and_totals(tmp_path):
    log = CallLog(tmp_path, "sess-1", PRICING)
    md = lambda m: Metadata(model_name=m, model_provider="prov")  # noqa: E731
    log.model_call(LLMMetrics(label="llm", request_id="r1", timestamp=1.0, duration=0.9, ttft=0.3,
                              cancelled=False, completion_tokens=50, prompt_tokens=1000,
                              prompt_cached_tokens=0, total_tokens=1050, tokens_per_second=55,
                              metadata=md("gpt-x")))
    log.model_call(STTMetrics(label="stt", request_id="r2", timestamp=1.0, duration=0.0,
                              audio_duration=60.0, streamed=True, metadata=md("nova-3")))
    log.model_call(TTSMetrics(label="tts", request_id="r3", timestamp=1.0, ttfb=0.2, duration=1.0,
                              audio_duration=3.0, cancelled=False, characters_count=200,
                              streamed=True, metadata=md("tts-x")))
    events = read(log)
    assert [e["kind"] for e in events] == ["llm", "stt", "tts"]
    llm = events[0]
    assert llm["model"] == "gpt-x" and llm["ttft"] == 0.3 and llm["prompt_tokens"] == 1000
    assert abs(llm["cost"] - (1000 * 2 + 50 * 8) / 1e6) < 1e-12
    s = log.summary()
    assert s["models"]["stt:prov:nova-3"]["audio_duration"] == 60.0
    assert s["estimated_cost"] > 0
    assert json.loads(log.summary_path.read_text())["room"] == "sess-1"


def test_turns(tmp_path):
    log = CallLog(tmp_path, "sess-2")
    user = ChatMessage(role="user", content=["two hundred thirty"],
                       metrics={"started_speaking_at": 10.0, "stopped_speaking_at": 11.5,
                                "end_of_turn_delay": 0.4})
    agent = ChatMessage(role="assistant", content=["I can do two fifty."], interrupted=True,
                        metrics={"started_speaking_at": 12.2, "llm_node_ttft": 0.35})
    log.turn(user)
    log.turn(agent)
    log.turn(SimpleNamespace(role="system"))  # ignored
    turns = [e for e in read(log) if e["type"] == "turn"]
    assert [t["speaker"] for t in turns] == ["participant", "agent"]
    assert turns[0]["text"] == "two hundred thirty" and turns[0]["end"] == 11.5
    assert turns[1]["interrupted"] is True and turns[1]["latency"]["llm_node_ttft"] == 0.35
    assert log.summary()["turns"] == 2
    assert log.summary()["estimated_cost"] is None  # no pricing configured


def test_prompt_hash_is_stable():
    assert prompt_hash("abc") == prompt_hash("abc") != prompt_hash("abd")

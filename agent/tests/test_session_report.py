from nego_agent import session_report as sr
from nego_agent.worker import instructions_for

ORIGIN = 1000.0


def rec(label, status="EGRESS_COMPLETE", start_ns=1_000_500_000_000, filename=None, dur_ns=60_000_000_000):
    return {"label": label, "status": status,
            "files": [{"filename": filename or f"sessions/x/{label}.ogg", "started_at_ns": start_ns,
                       "duration_ns": dur_ns}]}


def test_origin_prefers_mixed_file():
    recs = [rec("participant", start_ns=999_000_000_000), rec("mixed", start_ns=1_000_500_000_000)]
    assert sr.recording_origin_s(recs, 5.0) == 1000.5
    assert sr.recording_origin_s([rec("agent", start_ns=2_000_000_000)], 5.0) == 2.0
    assert sr.recording_origin_s([], 5.0) == 5.0


def test_build_turns():
    records = [
        {"speaker": "agent", "text": "Hi there, I could do one twenty.", "start": 1001.0, "end": 1003.25},
        {"speaker": "participant", "text": "  ", "start": 1004.0, "end": 1004.5},  # empty: skipped
        {"speaker": "participant", "text": "How about 100?", "start": 1005.0, "end": 1006.0,
         "transcript_confidence": 0.93, "interrupted": False},
        {"speaker": "agent", "text": "Sure.", "start": None, "end": None, "created_at": 999.0},
    ]
    turns = sr.build_turns(records, ORIGIN, human_role="buyer", agent_role="seller")
    assert [t["turn_index"] for t in turns] == [1, 2, 3]
    a, h, last = turns
    assert (a["speaker"], a["role"], a["start_ms"], a["end_ms"]) == ("agent", "seller", 1000, 3250)
    assert a["offer_value"] == 120 and a["stt_confidence"] is None
    assert (h["speaker"], h["role"], h["offer_value"], h["stt_confidence"]) == ("human", "buyer", 100, 0.93)
    assert h["offer_value_auto"] == "100"
    assert last["start_ms"] == 0 and last["end_ms"] == 0 and last["offer_value"] is None


def test_build_model_calls():
    calls = sr.build_model_calls([
        {"kind": "llm", "provider": "openai", "model": "gpt-x", "ttft": 0.42, "prompt_tokens": 900,
         "completion_tokens": 30, "cost": 0.002},
        {"kind": "tts", "provider": "openai", "model": "tts", "ttfb": 0.2, "audio_duration": 3.1},
        {"kind": "stt", "provider": None, "model": None, "duration": 0.0, "audio_duration": 5.0},
    ])
    assert calls[0]["latency_ms"] == 420 and calls[0]["input_tokens"] == 900 and calls[0]["cost_usd"] == 0.002
    assert calls[1]["latency_ms"] == 200 and calls[1]["audio_seconds"] == 3.1
    assert calls[2]["provider"] == "unknown" and calls[2]["latency_ms"] == 0


def test_build_audio_keeps_latest_complete_file_per_track():
    recs = [
        rec("participant", start_ns=1, filename="sessions/s/p-1.ogg"),
        rec("participant", start_ns=2, filename="sessions/s/p-2.ogg"),  # after a rejoin
        rec("agent", status="EGRESS_FAILED"),
        rec("mixed", filename="sessions/s/mixed.ogg"),
        rec("other"),
    ]
    audio = {a["track"]: a for a in sr.build_audio(recs, "bucket")}
    assert set(audio) == {"participant", "mixed"}
    assert audio["participant"]["uri"] == "s3://bucket/sessions/s/p-2.ogg"
    assert audio["mixed"]["duration_ms"] == 60000 and audio["mixed"]["format"] == "ogg"


def test_instructions_for_assignment():
    a = {"agent_role": "seller", "buyer_value": 180, "seller_cost": 90}
    text = instructions_for(a, "placeholder", "A used car.")
    assert "seller" in text and "90" in text and "180" not in text and "A used car." in text
    assert instructions_for(None, "placeholder", "x") == "placeholder"

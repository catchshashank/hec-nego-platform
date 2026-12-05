"""Append-only log of one call: session events, turns and every STT / LLM / TTS call.

One JSON object per line in <log_dir>/<room>/events.jsonl, each with:
  ts      wall-clock time on the worker (unix seconds, float)
  type    what happened (see below)
  ...     fields for that type

Types written:
  session_started   config snapshot (models, prompt, prompt hash, library versions)
  participant_joined / participant_left
  user_state / agent_state      speaking / listening / thinking changes (turn timing)
  transcript        final user transcripts as they arrive
  turn              one committed conversation turn: role, text, interrupted, start/stop
                    of speech, per-turn latencies (end of turn, LLM first token, TTS first byte)
  model_call        one STT, LLM, TTS or end-of-turn call: provider, model, latency, usage,
                    estimated cost
  recording_*       egress started / stopped / error, with server timestamps
  error, session_closed

At the end, summary.json holds totals (turns, per-model usage and cost, recordings).
Both files are uploaded next to the audio in object storage.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("nego-agent.call-log")


def prompt_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _jsonable(v: Any) -> Any:
    if hasattr(v, "model_dump"):
        return v.model_dump(mode="json", exclude_none=True)
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    if isinstance(v, Path):
        return str(v)
    return str(v)


def estimate_cost(pricing: dict, kind: str, model: str | None, usage: dict) -> float | None:
    """Cost in the pricing file's currency, or None when no rate is configured.

    pricing = {"llm": {"<model>": {"input_per_1m": .., "output_per_1m": .., "cached_input_per_1m": ..}},
               "stt": {"<model>": {"per_minute": ..}},
               "tts": {"<model>": {"per_1m_chars": ..}}}
    """
    rates = (pricing.get(kind) or {}).get(model or "")
    if not rates:
        return None
    if kind == "llm":
        cached = usage.get("prompt_cached_tokens", 0)
        uncached = usage.get("prompt_tokens", 0) - cached
        return (
            uncached * rates.get("input_per_1m", 0)
            + cached * rates.get("cached_input_per_1m", rates.get("input_per_1m", 0))
            + usage.get("completion_tokens", 0) * rates.get("output_per_1m", 0)
        ) / 1_000_000
    if kind == "stt":
        return usage.get("audio_duration", 0) / 60 * rates.get("per_minute", 0)
    if kind == "tts":
        return usage.get("characters_count", 0) / 1_000_000 * rates.get("per_1m_chars", 0)
    return None


# Which metric fields to keep for each model call, by metrics type.
_CALL_FIELDS = {
    "stt_metrics": ("request_id", "duration", "audio_duration", "streamed", "input_tokens", "output_tokens"),
    "llm_metrics": (
        "request_id", "speech_id", "duration", "ttft", "cancelled", "prompt_tokens",
        "prompt_cached_tokens", "completion_tokens", "total_tokens", "tokens_per_second",
    ),
    "tts_metrics": (
        "request_id", "speech_id", "segment_id", "ttfb", "duration", "audio_duration",
        "cancelled", "characters_count", "streamed",
    ),
    "eou_metrics": ("speech_id", "end_of_utterance_delay", "transcription_delay", "on_user_turn_completed_delay"),
    "eot_inference_metrics": ("total_duration", "detection_delay", "prediction_duration"),
    "vad_metrics": ("idle_time", "inference_duration_total", "inference_count"),
}
_KIND = {"stt_metrics": "stt", "llm_metrics": "llm", "tts_metrics": "tts"}


class CallLog:
    def __init__(self, log_dir: Path, room_name: str, pricing: dict | None = None):
        self.dir = Path(log_dir) / room_name
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.dir / "events.jsonl"
        self.summary_path = self.dir / "summary.json"
        self._fh = self.events_path.open("a", encoding="utf-8")
        self._pricing = pricing or {}
        self.room_name = room_name
        self.turns = 0
        self.errors = 0
        self.totals: dict[str, dict[str, float]] = {}
        # Kept in memory too, so the worker can post them to the session service at the end.
        self.turn_records: list[dict] = []
        self.model_call_records: list[dict] = []

    # -- writing ---------------------------------------------------------------

    def write(self, type_: str, **fields: Any) -> dict:
        rec = {"ts": time.time(), "type": type_, **fields}
        self._fh.write(json.dumps(rec, default=_jsonable, ensure_ascii=False) + "\n")
        self._fh.flush()
        return rec

    # -- typed helpers used by the session hooks ------------------------------------

    def model_call(self, metrics: Any) -> None:
        mtype = getattr(metrics, "type", "unknown")
        if mtype == "vad_metrics":
            return  # periodic VAD stats; too chatty and not a model call
        fields = {k: getattr(metrics, k, None) for k in _CALL_FIELDS.get(mtype, ())}
        md = getattr(metrics, "metadata", None)
        provider = getattr(md, "model_provider", None) if md else None
        model = getattr(md, "model_name", None) if md else None
        kind = _KIND.get(mtype, mtype.removesuffix("_metrics"))
        cost = estimate_cost(self._pricing, kind, model, fields) if kind in ("stt", "llm", "tts") else None
        rec = self.write(
            "model_call",
            kind=kind,
            provider=provider,
            model=model,
            label=getattr(metrics, "label", None),
            started_at=getattr(metrics, "timestamp", None),
            cost=cost,
            **fields,
        )
        if kind in ("stt", "llm", "tts"):
            self.model_call_records.append(rec)
            key = f"{kind}:{provider}:{model}"
            t = self.totals.setdefault(key, {"calls": 0, "cost": 0.0})
            t["calls"] += 1
            for k in ("audio_duration", "prompt_tokens", "completion_tokens", "characters_count"):
                if fields.get(k):
                    t[k] = t.get(k, 0) + fields[k]
            if cost is not None:
                t["cost"] += cost

    def turn(self, item: Any) -> None:
        role = getattr(item, "role", None)
        if role not in ("user", "assistant"):
            return
        self.turns += 1
        metrics = dict(getattr(item, "metrics", {}) or {})
        rec = self.write(
            "turn",
            index=self.turns,
            item_id=getattr(item, "id", None),
            speaker="agent" if role == "assistant" else "participant",
            text=getattr(item, "text_content", None),
            interrupted=getattr(item, "interrupted", False),
            transcript_confidence=getattr(item, "transcript_confidence", None),
            start=metrics.get("started_speaking_at"),
            end=metrics.get("stopped_speaking_at"),
            latency=metrics,
            created_at=getattr(item, "created_at", None),
        )
        self.turn_records.append(rec)

    def summary(self, **extra: Any) -> dict:
        total_cost = sum(t["cost"] for t in self.totals.values())
        s = {
            "room": self.room_name,
            "turns": self.turns,
            "errors": self.errors,
            "models": self.totals,
            "estimated_cost": total_cost if self._pricing else None,
            **extra,
        }
        self.summary_path.write_text(json.dumps(s, indent=2, default=_jsonable))
        return s

    def close(self) -> None:
        if not self._fh.closed:
            self._fh.close()

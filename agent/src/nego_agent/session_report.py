"""Turns the call log into the session service's records (docs/session-api.md).

Posted once, at the end of the call, when the recording start time is known:
  - turns, numbered from 1, with start/end in ms from the start of the recording
    (the "recording clock" in docs/data-model.md), the offer the extractor found,
    and every number it saw
  - one model call per STT / LLM / TTS request
  - the three audio tracks
"""

from __future__ import annotations

from .price_extractor import extract_prices, last_offer


def recording_origin_s(recordings: list[dict], fallback_s: float) -> float:
    """Start of the recording clock in unix seconds: the earliest file start LiveKit reports
    for the mixed file (or any file if the mixed one is missing)."""
    def starts(rs):
        return [
            f["started_at_ns"] / 1e9
            for r in rs
            for f in r.get("files", [])
            if f.get("started_at_ns")
        ]

    mixed = starts([r for r in recordings if r.get("label") == "mixed"])
    any_ = starts(recordings)
    if mixed:
        return min(mixed)
    if any_:
        return min(any_)
    return fallback_s


def _ms(t: float | None, origin_s: float) -> int:
    if t is None:
        return 0
    return max(0, round((t - origin_s) * 1000))


def build_turns(turn_records: list[dict], origin_s: float, human_role: str, agent_role: str) -> list[dict]:
    out = []
    for rec in turn_records:
        text = (rec.get("text") or "").strip()
        if not text:
            continue
        human = rec["speaker"] == "participant"
        start = rec.get("start") or rec.get("created_at")
        end = rec.get("end") or start
        prices = extract_prices(text)
        start_ms, end_ms = _ms(start, origin_s), _ms(end, origin_s)
        out.append(
            {
                "turn_index": len(out) + 1,
                "speaker": "human" if human else "agent",
                "role": human_role if human else agent_role,
                "start_ms": start_ms,
                "end_ms": max(end_ms, start_ms),
                "text": text,
                "offer_value": last_offer(text),
                "offer_value_auto": ",".join(f"{p:g}" for p in prices) or None,
                "interrupted": bool(rec.get("interrupted")),
                "stt_confidence": rec.get("transcript_confidence") if human else None,
            }
        )
    return out


def build_model_calls(records: list[dict]) -> list[dict]:
    out = []
    for r in records:
        kind = r.get("kind")
        latency = r.get("ttft") if kind == "llm" else r.get("ttfb") if kind == "tts" else r.get("duration")
        out.append(
            {
                "kind": kind,
                "provider": r.get("provider") or "unknown",
                "model": r.get("model") or "unknown",
                "latency_ms": round(latency * 1000) if latency is not None else None,
                "input_tokens": r.get("prompt_tokens"),
                "output_tokens": r.get("completion_tokens"),
                "audio_seconds": r.get("audio_duration"),
                "cost_usd": r.get("cost"),
                "params": {"request_id": r.get("request_id"), "cancelled": r.get("cancelled")},
            }
        )
    return out


def build_audio(recordings: list[dict], bucket: str) -> list[dict]:
    """One entry per complete track. On a rejoin there can be two files for a track;
    the later one is kept (the session service stores one row per track)."""
    by_track: dict[str, dict] = {}
    for r in recordings:
        if r.get("status") != "EGRESS_COMPLETE" or r.get("label") not in ("participant", "agent", "mixed"):
            continue
        for f in r.get("files", []):
            if not f.get("filename"):
                continue
            entry = {
                "track": r["label"],
                "uri": f"s3://{bucket}/{f['filename']}",
                "format": "ogg",
                "duration_ms": round(f.get("duration_ns", 0) / 1e6) or None,
                "_start": f.get("started_at_ns", 0),
            }
            prev = by_track.get(r["label"])
            if prev is None or entry["_start"] >= prev["_start"]:
                by_track[r["label"]] = entry
    return [{k: v for k, v in e.items() if k != "_start"} for e in by_track.values()]

"""Builds the speech-to-text, LLM, text-to-speech and turn-detection components.

Providers are called directly through their plugins (not through LiveKit Inference),
so each provider's EU endpoint and DPA apply. Add a provider by adding a branch here.
"""

from __future__ import annotations

from livekit.agents import inference

from .voice_config import ModelConfig


def build_stt(m: ModelConfig):
    if m.stt_provider == "deepgram":
        from livekit.plugins import deepgram

        kwargs = dict(model=m.stt_model, language=m.stt_language, keyterm=list(m.stt_keyterms))
        if m.stt_base_url:
            kwargs["base_url"] = m.stt_base_url
        return deepgram.STT(**kwargs)
    if m.stt_provider == "openai":
        from livekit.plugins import openai

        kwargs = dict(model=m.stt_model, language=m.stt_language)
        if m.stt_base_url:
            kwargs["base_url"] = m.stt_base_url
        return openai.STT(**kwargs)
    raise ValueError(f"unknown STT_PROVIDER {m.stt_provider!r}")


def build_llm(m: ModelConfig):
    if m.llm_provider == "openai":
        from livekit.plugins import openai

        kwargs = dict(model=m.llm_model, temperature=m.llm_temperature)
        if m.llm_base_url:
            kwargs["base_url"] = m.llm_base_url
        return openai.LLM(**kwargs)
    raise ValueError(f"unknown LLM_PROVIDER {m.llm_provider!r}")


def build_tts(m: ModelConfig):
    if m.tts_provider == "openai":
        from livekit.plugins import openai

        kwargs = dict(model=m.tts_model, voice=m.tts_voice)
        if m.tts_base_url:
            kwargs["base_url"] = m.tts_base_url
        return openai.TTS(**kwargs)
    if m.tts_provider == "cartesia":
        from livekit.plugins import cartesia

        kwargs = dict(model=m.tts_model, voice=m.tts_voice)
        if m.tts_base_url:
            kwargs["base_url"] = m.tts_base_url
        return cartesia.TTS(**kwargs)
    raise ValueError(f"unknown TTS_PROVIDER {m.tts_provider!r}")


def build_turn_detector(m: ModelConfig):
    """'local' runs the small end-of-turn model on the worker, so no audio leaves it."""
    if m.turn_detector == "local":
        return inference.TurnDetector(version="v1-mini")
    if m.turn_detector == "cloud":
        return inference.TurnDetector(version="v1")
    if m.turn_detector in ("vad", "stt"):
        return m.turn_detector
    raise ValueError(f"unknown TURN_DETECTOR {m.turn_detector!r}")

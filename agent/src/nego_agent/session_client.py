"""Thin client for the session service's agent endpoints (docs/session-api.md)."""

from __future__ import annotations

import httpx


class SessionClient:
    def __init__(self, base_url: str, service_token: str, timeout: float = 5.0):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"X-Service-Token": service_token},
            timeout=timeout,
        )

    def get_session(self, session_id: str) -> dict:
        r = self._http.get(f"/v1/agent/sessions/{session_id}")
        r.raise_for_status()
        return r.json()

    def add_turn(self, session_id: str, turn: dict) -> None:
        self._http.post(f"/v1/agent/sessions/{session_id}/turns", json=turn).raise_for_status()

    def add_model_call(self, session_id: str, call: dict) -> None:
        self._http.post(f"/v1/agent/sessions/{session_id}/model-calls", json=call).raise_for_status()

    def add_audio(self, session_id: str, track: str, uri: str, **extra) -> None:
        self._http.post(
            f"/v1/agent/sessions/{session_id}/audio", json={"track": track, "uri": uri, **extra}
        ).raise_for_status()

    def add_event(self, session_id: str, type_: str, **payload) -> None:
        self._http.post(
            f"/v1/agent/sessions/{session_id}/events", json={"type": type_, "payload": payload}
        ).raise_for_status()

    def set_outcome(self, session_id: str, outcome: str, agreed_price: float | None = None,
                    flags: list[str] | None = None) -> None:
        self._http.post(
            f"/v1/agent/sessions/{session_id}/outcome",
            json={"outcome": outcome, "agreed_price": agreed_price, "flags": flags or []},
        ).raise_for_status()

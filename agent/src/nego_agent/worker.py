"""LiveKit Agents entrypoint (week 2).

One worker job per room. The flow per session:
  1. Read the session id from the room name (nego-<uuid>) and fetch the assignment
     from the session service (roles, values, agent design).
  2. Build the system prompt from the design (prompts.system_prompt).
  3. Run the cascaded pipeline: streaming STT -> LLM -> guardrails -> TTS, with turn
     detection and barge-in from the framework.
  4. After each turn: extract the offer, post the turn (numbered from 1, with word
     timings, offer_value, heddaya_acts and offer_type) and its model calls.
  5. At the end: post the outcome with the agreement turn, and register the three tracks.
     The session service turns this into the Study 1 files (docs/data-model.md).

Not implemented yet: this file marks the interface for the LiveKit spike.
"""

ROOM_PREFIX = "nego-"


def session_id_from_room(room_name: str) -> str:
    if not room_name.startswith(ROOM_PREFIX):
        raise ValueError(f"unexpected room name {room_name!r}")
    return room_name[len(ROOM_PREFIX):]

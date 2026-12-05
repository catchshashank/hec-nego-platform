from types import SimpleNamespace

from livekit.protocol import egress as eg

from nego_agent.recording import RecordingMonitor

S = eg.EgressStatus


def info(eid, status, track=None, error=""):
    i = eg.EgressInfo(egress_id=eid, status=status, error=error, started_at=1, ended_at=2)
    if track:
        i.track.CopyFrom(eg.TrackEgressRequest(track_id=track))
    else:
        i.room_composite.CopyFrom(eg.RoomCompositeEgressRequest(audio_only=True))
    i.file_results.add(filename=f"{eid}.ogg", size=10, duration=5)
    return i


class FakeEgress:
    def __init__(self, rounds):
        self.rounds = rounds  # successive list_egress results
        self.stopped = []

    async def list_egress(self, req):
        items = self.rounds[0] if len(self.rounds) == 1 else self.rounds.pop(0)
        return SimpleNamespace(items=items)

    async def stop_egress(self, req):
        self.stopped.append(req.egress_id)


def make(rounds):
    events = []
    fake = FakeEgress(rounds)
    mon = RecordingMonitor(SimpleNamespace(egress=fake), "sess-abc", lambda t, p: events.append((t, p)))
    mon.track_published("TR_p", "participant")
    mon.track_published("TR_a", "agent")
    return mon, fake, events


async def test_check_reports_missing_tracks():
    mon, _, events = make([[info("EG_m", S.EGRESS_ACTIVE), info("EG_p", S.EGRESS_ACTIVE, "TR_p")]])
    missing = await mon.check()
    assert missing == []  # agent track not recording yet is only "pending" at this point
    assert events[-1][1]["agent_pending"] == ["agent:TR_a"]
    t, p = events[-1]
    assert t == "recording_check" and {r["label"] for r in p["running"]} == {"mixed", "participant"}


async def test_finish_stops_mixed_and_waits_for_uploads():
    running = [info("EG_m", S.EGRESS_ACTIVE), info("EG_p", S.EGRESS_ENDING, "TR_p"),
               info("EG_a", S.EGRESS_ACTIVE, "TR_a")]
    done = [info("EG_m", S.EGRESS_COMPLETE), info("EG_p", S.EGRESS_COMPLETE, "TR_p"),
            info("EG_a", S.EGRESS_COMPLETE, "TR_a")]
    mon, fake, events = make([running, running, done])
    items = await mon.finish(timeout_s=5, poll_s=0)
    assert fake.stopped == ["EG_m"]  # only the mixed recording is stopped by hand
    assert {e["label"]: e["status"] for e in items} == {
        "mixed": "EGRESS_COMPLETE", "participant": "EGRESS_COMPLETE", "agent": "EGRESS_COMPLETE"}
    assert [t for t, _ in events].count("recording_final") == 3
    assert "recording_incomplete" not in [t for t, _ in events]


async def test_finish_flags_failed_track():
    mon, _, events = make([[info("EG_m", S.EGRESS_COMPLETE),
                            info("EG_p", S.EGRESS_FAILED, "TR_p", error="track not found"),
                            info("EG_a", S.EGRESS_COMPLETE, "TR_a")]])
    await mon.finish(timeout_s=1, poll_s=0)
    assert events[-1] == ("recording_incomplete", {"missing": ["participant"]})


async def test_check_flags_unrecorded_participant():
    mon, _, _ = make([[info("EG_a", S.EGRESS_ACTIVE, "TR_a")]])
    assert await mon.check() == ["participant:TR_p", "mixed"]

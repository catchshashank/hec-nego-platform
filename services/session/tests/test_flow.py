import csv
import io

from conftest import AGENT


def _start(client, pid="P1"):
    r = client.post("/v1/sessions", json={"participant_id": pid})
    assert r.status_code == 201
    sid = r.json()["id"]
    r = client.post(f"/v1/sessions/{sid}/begin")
    assert r.status_code == 200
    return sid, r.json()


def test_full_session_flow(client):
    sid, s = _start(client)
    assert s["state"] == "briefing"
    brief = s["brief"]
    assert brief["role"] in ("buyer", "seller")
    assert brief["prep_seconds"] == 300

    agent_view = client.get(f"/v1/agent/sessions/{sid}", headers=AGENT).json()
    assert agent_view["human_role"] == brief["role"]
    assert agent_view["agent_role"] != brief["role"]
    own = agent_view["buyer_value"] if brief["role"] == "buyer" else agent_view["seller_cost"]
    assert brief["private_value"] == own

    r = client.post(f"/v1/sessions/{sid}/call/start")
    assert r.status_code == 200 and r.json()["room_name"] == f"nego-{sid}"

    human, agent = agent_view["human_role"], agent_view["agent_role"]
    turns = [
        dict(turn_index=1, speaker="agent", role=agent, start_ms=0, end_ms=2100,
             text="Hi, thanks for joining."),
        dict(turn_index=2, speaker="human", role=human, start_ms=2600, end_ms=5200,
             text="I could do one twenty.", offer_value=120, heddaya_acts=["n"],
             offer_type="opening offer", stt_confidence=0.93,
             words=[{"word": "I", "start_ms": 2600, "end_ms": 2700, "score": 0.99}]),
    ]
    for t in turns:
        assert client.post(f"/v1/agent/sessions/{sid}/turns", headers=AGENT, json=t).status_code == 201
    dup = client.post(f"/v1/agent/sessions/{sid}/turns", headers=AGENT, json=turns[0])
    assert dup.status_code == 409

    for track in ("participant", "agent", "mixed"):
        r = client.post(f"/v1/agent/sessions/{sid}/audio", headers=AGENT,
                        json={"track": track, "uri": f"s3://audio/sessions/{sid}/{track}.ogg"})
        assert r.status_code == 204
    r = client.post(f"/v1/agent/sessions/{sid}/model-calls", headers=AGENT,
                    json={"kind": "llm", "provider": "x", "model": "m", "latency_ms": 640})
    assert r.status_code == 204

    r = client.post(f"/v1/agent/sessions/{sid}/outcome", headers=AGENT,
                    json={"outcome": "deal", "agreed_price": 120, "agreement_turn": 2})
    assert r.status_code == 204
    assert client.get(f"/v1/sessions/{sid}").json()["state"] == "ended"

    r = client.post(f"/v1/sessions/{sid}/confirm", json={"outcome": "deal", "price": 120})
    body = r.json()
    assert body["state"] == "completed"
    assert f"session_id={sid}" in body["completion_redirect_url"]

    rows = list(csv.DictReader(io.StringIO(
        client.get("/v1/admin/exports/turns.csv", headers=AGENT).text)))
    assert [r["role"] for r in rows] == [agent, human]
    assert rows[1]["start_s"] == "2.6" and rows[1]["offer_value"] == "120.0"
    assert rows[1]["heddaya_acts"] == "n" and rows[1]["agreement"] == "True"

    sess = list(csv.DictReader(io.StringIO(
        client.get("/v1/admin/exports/sessions.csv", headers=AGENT).text)))
    assert sess[0]["outcome"] == "deal" and sess[0]["n_turns"] == "2"
    assert sess[0]["audio_mixed"].endswith("mixed.ogg")
    assert sess[0]["flags"] == ""


def test_rejoin_returns_same_session_and_never_rerandomises(client):
    sid, s = _start(client, "P2")
    r = client.post("/v1/sessions", json={"participant_id": "P2"})
    assert r.status_code == 200 and r.json()["id"] == sid
    again = client.post(f"/v1/sessions/{sid}/begin").json()
    assert again["brief"] == s["brief"]


def test_roles_stay_balanced(client):
    roles = [_start(client, f"B{i}")[1]["brief"]["role"] for i in range(10)]
    assert roles.count("buyer") == 5


def test_outcome_mismatch_is_flagged(client):
    sid, s = _start(client, "P3")
    client.post(f"/v1/sessions/{sid}/call/start")
    client.post(f"/v1/agent/sessions/{sid}/outcome", headers=AGENT,
                json={"outcome": "deal", "agreed_price": 140})
    client.post(f"/v1/sessions/{sid}/confirm", json={"outcome": "deal", "price": 130})
    sess = list(csv.DictReader(io.StringIO(
        client.get("/v1/admin/exports/sessions.csv", headers=AGENT).text)))
    assert sess[0]["flags"] == "outcome_mismatch"


def test_agent_endpoints_need_token(client):
    sid, _ = _start(client, "P4")
    assert client.get(f"/v1/agent/sessions/{sid}").status_code == 401
    assert client.get("/v1/admin/exports/turns.csv").status_code == 401


def test_turn_role_must_match_assignment(client):
    sid, s = _start(client, "P5")
    client.post(f"/v1/sessions/{sid}/call/start")
    wrong = "seller" if s["brief"]["role"] == "buyer" else "buyer"
    r = client.post(f"/v1/agent/sessions/{sid}/turns", headers=AGENT,
                    json={"turn_index": 1, "speaker": "human", "role": wrong,
                          "start_ms": 0, "end_ms": 10, "text": "hi"})
    assert r.status_code == 422


def test_design_quota_without_replacement(client):
    for role in ("buyer", "seller"):
        client.put(f"/v1/agent/designs/zs-{role}-v0", headers=AGENT,
                   json={"id": f"zs-{role}-v0", "agent_role": role, "version": "0",
                         "prompt_hash": "abc", "llm_model": "m", "quota": 1})
    _start(client, "Q1")
    _start(client, "Q2")
    r = client.post("/v1/sessions", json={"participant_id": "Q3"})
    r = client.post(f"/v1/sessions/{r.json()['id']}/begin")
    assert r.status_code == 503

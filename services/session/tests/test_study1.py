"""The Study 1 exports must match the nego-transcribe layout column for column."""

import csv
import io
import zipfile

from conftest import AGENT

# Headers copied from Study 1 files (nego-transcribe data/04_final_draft and registry/).
STUDY1_TURNS = ("conversation_id,turn_idx,role,study_id,start_s,end_s,duration_s,text,offer_value,"
                "offer_value_auto,heddaya_acts,heddaya_numeric,offer_type,agreement,short_turn,edited,"
                "source_turns,reviewer")
STUDY1_WORDS = "conversation_id,word,start,end,score,turn_idx,role,edited_turn"
STUDY1_CONVERSATIONS = ("conversation_id,session,master_file_id,second_file_id,match_score,"
                        "buyer_study_id,seller_study_id,pair_confidence,notes,deal,agreed_price,"
                        "agreement_turn,survey_buyer,survey_seller,deal_check")


def _session_with_call(client, pid):
    sid = client.post("/v1/sessions", json={"participant_id": pid}).json()["id"]
    client.post(f"/v1/sessions/{sid}/begin")
    client.post(f"/v1/sessions/{sid}/call/start")
    a = client.get(f"/v1/agent/sessions/{sid}", headers=AGENT).json()
    return sid, a


def _turn(client, sid, **t):
    r = client.post(f"/v1/agent/sessions/{sid}/turns", headers=AGENT, json=t)
    assert r.status_code == 201, r.text


def _rows(client, name):
    return list(csv.DictReader(io.StringIO(
        client.get(f"/v1/admin/exports/{name}", headers=AGENT).text)))


def test_headers_match_study1(client):
    _session_with_call(client, "H1")
    for name, header in [("turns.csv", STUDY1_TURNS), ("words.csv", STUDY1_WORDS),
                         ("conversations.csv", STUDY1_CONVERSATIONS)]:
        text = client.get(f"/v1/admin/exports/{name}", headers=AGENT).text
        assert text.splitlines()[0] == header


def test_merges_same_speaker_turns_and_marks_agreement(client):
    sid, a = _session_with_call(client, "M1")
    h, g = a["human_role"], a["agent_role"]
    w = lambda word, s, e: {"word": word, "start_ms": s, "end_ms": e, "score": 0.9}  # noqa: E731
    _turn(client, sid, turn_index=1, speaker="agent", role=g, start_ms=0, end_ms=3000,
          text="Hello there.", words=[w("Hello", 0, 400), w("there.", 450, 900)])
    _turn(client, sid, turn_index=2, speaker="human", role=h, start_ms=3200, end_ms=3900,
          text="Mhm.", words=[w("Mhm.", 3200, 3900)])
    # human keeps talking after a pause: a second raw turn, same speaker
    _turn(client, sid, turn_index=3, speaker="human", role=h, start_ms=4500, end_ms=7000,
          text="I can offer one twenty.", offer_value=120, offer_value_auto="120",
          heddaya_acts=["n"], offer_type="opening offer", words=[w("I", 4500, 4600)])
    _turn(client, sid, turn_index=4, speaker="agent", role=g, start_ms=7400, end_ms=9100,
          text="One forty, final.", offer_value=140, heddaya_acts=["n", "a"],
          offer_type="counteroffer")
    _turn(client, sid, turn_index=5, speaker="human", role=h, start_ms=9500, end_ms=10200,
          text="Deal at one forty.", offer_value=140, heddaya_acts=["e"], offer_type="acceptance")
    client.post(f"/v1/agent/sessions/{sid}/outcome", headers=AGENT,
                json={"outcome": "deal", "agreed_price": 140, "agreement_turn": 5})
    client.post(f"/v1/sessions/{sid}/confirm", json={"outcome": "deal", "price": 140})

    turns = _rows(client, "turns.csv")
    assert [t["turn_idx"] for t in turns] == ["1", "2", "3", "4"]
    two = turns[1]
    assert two["source_turns"] == "2,3"
    assert two["text"] == "Mhm. I can offer one twenty."
    assert (two["start_s"], two["end_s"], two["duration_s"]) == ("3.2", "7.0", "3.8")
    assert two["offer_value"] == "120.0" and two["heddaya_numeric"] == "120"
    assert two["short_turn"] == "False" and two["edited"] == "False"
    assert turns[2]["heddaya_acts"] == "n,a"
    assert turns[3]["agreement"] == "True" and turns[3]["short_turn"] == "True"
    assert turns[0]["study_id"] == f"AI-{a['agent_design_id']}"
    assert turns[1]["study_id"] == "M1"

    words = _rows(client, "words.csv")
    assert [x["turn_idx"] for x in words] == ["1", "1", "2", "2"]
    assert words[1]["start"] == "0.45" and words[2]["role"] == h

    conv = _rows(client, "conversations.csv")[0]
    assert conv["deal"] == "deal" and conv["agreed_price"] == "140"
    assert conv["agreement_turn"] == "4" and conv["deal_check"] == "ok"
    assert conv[f"{h}_study_id"] == "M1"
    assert conv[f"survey_{h}"] == "Yes 140"


def test_deal_check_reports_price_mismatch(client):
    sid, a = _session_with_call(client, "D1")
    client.post(f"/v1/agent/sessions/{sid}/outcome", headers=AGENT,
                json={"outcome": "deal", "agreed_price": 150})
    client.post(f"/v1/sessions/{sid}/confirm", json={"outcome": "deal", "price": 145})
    conv = _rows(client, "conversations.csv")[0]
    assert conv["deal_check"] == f"{a['human_role']} survey price 145"


def test_bundle_has_nego_transcribe_layout(client):
    _session_with_call(client, "Z1")
    r = client.get("/v1/admin/exports/study1.zip", headers=AGENT)
    names = sorted(zipfile.ZipFile(io.BytesIO(r.content)).namelist())
    assert names == ["data/04_final/turns.csv", "data/04_final/words.csv", "registry/conversations.csv"]

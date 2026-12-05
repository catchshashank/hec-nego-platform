"""Simulate sessions through the API and write the Study 1 export bundle into a folder.

Use it to check that the nego-transcribe scripts still run on platform data:

    python scripts/simulate_study1_bundle.py --out C:/tmp/nt-copy --sessions 6
    # copy nego-transcribe's scripts/, src/ and config.yaml into C:/tmp/nt-copy, then
    cd C:/tmp/nt-copy && python scripts/step6_export.py

Uses a throwaway SQLite database; text is placeholder words, never real data.
"""

import argparse
import io
import os
import random
import sys
import tempfile
import zipfile
from pathlib import Path

os.environ["NEGO_DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/sim.db"
os.environ["NEGO_SERVICE_TOKEN"] = "sim"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

H = {"X-Service-Token": "sim"}


def simulate(c: TestClient, rng: random.Random, pid: str, deal: bool) -> None:
    sid = c.post("/v1/sessions", json={"participant_id": pid}).json()["id"]
    c.post(f"/v1/sessions/{sid}/begin")
    c.post(f"/v1/sessions/{sid}/call/start")
    a = c.get(f"/v1/agent/sessions/{sid}", headers=H).json()
    t_ms, idx, speaker = 0, 0, "agent"
    price = {"buyer": a["seller_cost"], "seller": a["buyer_value"]}
    for _ in range(rng.randint(14, 24)):
        idx += 1
        if idx > 1 and rng.random() >= 0.15:  # 15%: same speaker goes on after a pause
            speaker = "human" if speaker == "agent" else "agent"
        role = a["human_role"] if speaker == "human" else a["agent_role"]
        words, w_ms = [], t_ms
        for i in range(rng.randint(1, 25)):
            d = rng.randint(120, 400)
            words.append({"word": f"w{i}", "start_ms": w_ms, "end_ms": w_ms + d, "score": 0.9})
            w_ms += d + rng.choice([20, 40, 250])
        offer = None
        if rng.random() < 0.4:
            price[role] += 5 if role == "buyer" else -5
            offer = price[role]
        c.post(f"/v1/agent/sessions/{sid}/turns", headers=H, json={
            "turn_index": idx, "speaker": speaker, "role": role, "start_ms": t_ms, "end_ms": w_ms,
            "text": " ".join(w["word"] for w in words), "offer_value": offer,
            "heddaya_acts": ["n"] if offer else [], "words": words})
        t_ms = max(0, w_ms + rng.choice([-300, 200, 600, 1200]))
    agreed = round((a["buyer_value"] + a["seller_cost"]) / 2) if deal else None
    c.post(f"/v1/agent/sessions/{sid}/outcome", headers=H, json={
        "outcome": "deal" if deal else "no_deal", "agreed_price": agreed,
        "agreement_turn": idx if deal else None})
    c.post(f"/v1/sessions/{sid}/confirm",
           json={"outcome": "deal", "price": agreed} if deal else {"outcome": "no_deal"})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--sessions", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    with TestClient(app) as c:
        for role in ("buyer", "seller"):
            c.put(f"/v1/agent/designs/sim-{role}", headers=H, json={
                "id": f"sim-{role}", "agent_role": role, "version": "0",
                "prompt_hash": "sim", "llm_model": "sim"})
        for p in range(args.sessions):
            simulate(c, rng, f"SIM-{p + 1}", deal=p % 3 != 0)
        z = c.get("/v1/admin/exports/study1.zip", headers=H).content
    zipfile.ZipFile(io.BytesIO(z)).extractall(args.out)
    print(f"Wrote data/04_final/turns.csv, words.csv and registry/conversations.csv to {args.out}")


if __name__ == "__main__":
    main()

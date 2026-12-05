"""Register every design in agent/designs/ with the session service.

    python scripts/register_designs.py --url http://localhost:8000 --token dev-service-token
"""

import argparse
import json
import pathlib

import httpx

from nego_agent.case import load_case
from nego_agent.prompts import build_system_prompt, prompt_hash


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--token", default="dev-service-token")
    args = ap.parse_args()
    root = pathlib.Path(__file__).resolve().parents[1] / "designs"
    for path in sorted(root.glob("*.json")):
        design = json.loads(path.read_text())
        # Hash of the prompt the agent actually uses, built for the bundled case with no
        # private value (the default design never shows the value to the LLM).
        design["prompt_hash"] = prompt_hash(
            build_system_prompt(load_case(), design["agent_role"], None, False)
        )
        r = httpx.put(
            f"{args.url}/v1/agent/designs/{design['id']}",
            headers={"X-Service-Token": args.token},
            json=design,
        )
        r.raise_for_status()
        print("registered", design["id"])


if __name__ == "__main__":
    main()

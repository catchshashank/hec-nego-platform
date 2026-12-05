"""Register every design in agent/designs/ with the session service.

    python scripts/register_designs.py --url http://localhost:8000 --token dev-service-token
"""

import argparse
import json
import pathlib

import httpx

from nego_agent.prompts import prompt_hash, system_prompt

PRODUCT_INFO_PLACEHOLDER = "Product information is loaded from the case file."


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--token", default="dev-service-token")
    args = ap.parse_args()
    root = pathlib.Path(__file__).resolve().parents[1] / "designs"
    for path in sorted(root.glob("*.json")):
        design = json.loads(path.read_text())
        # Hash of the template with placeholder values; identifies the prompt version.
        design["prompt_hash"] = prompt_hash(
            system_prompt(design["agent_role"], 0, PRODUCT_INFO_PLACEHOLDER)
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

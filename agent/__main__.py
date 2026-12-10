"""CLI: run the decision engine against a simulated IVR tree."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .policy import RuleBasedPolicy
from .session import Session
from .simulator import SimulatorTransport

DEFAULT_TREE = Path(__file__).resolve().parent / "trees" / "bank.json"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="autivrtel",
        description="Run the AutoIVRTel decision engine against a simulated IVR tree.",
    )
    parser.add_argument("--tree", type=Path, default=DEFAULT_TREE, help="IVR tree JSON file")
    parser.add_argument("--goal", default="转人工", help="call goal, e.g. 转人工")
    parser.add_argument("--max-steps", type=int, default=40, help="hard loop guard")
    parser.add_argument("--json", action="store_true", help="print the decision log as JSON")
    args = parser.parse_args(argv)

    tree = json.loads(args.tree.read_text(encoding="utf-8"))
    session = Session(
        SimulatorTransport(tree),
        RuleBasedPolicy(goal=args.goal),
        max_steps=args.max_steps,
    )
    result = session.run()

    if args.json:
        payload = {
            "reached_human": result.reached_human,
            "steps": result.steps,
            "log": result.log,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for record in result.log:
            event = f'{record["event_type"]}: {record["event_text"]}'
            action = record["action_type"]
            if record["action_value"]:
                action += f' {record["action_value"]}'
            print(f'[{record["step"]:02d}] {event[:58]:<58} -> {action}  # {record["reason"]}')
        print(f"\nreached_human={result.reached_human} steps={result.steps}")

    return 0 if result.reached_human else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""CLI: run the decision engine against a simulated IVR tree."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .policy import RuleBasedPolicy
from .session import Session
from .simulator import SimulatorTransport
from .types import CallGoal, build_goals

DEFAULT_TREE = Path(__file__).resolve().parent / "trees" / "carrier.json"


def build_policy(policy_name: str, goal: CallGoal):
    if policy_name == "llm":
        from .llm import OpenAICompatibleClient
        from .policy import LLMPolicy

        return LLMPolicy(
            OpenAICompatibleClient.from_env(),
            goal=goal.description,
            goal_kind=goal.kind,
        )
    return RuleBasedPolicy(goal=goal.description, goal_kind=goal.kind)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="autivrtel",
        description="Run the AutoIVRTel decision engine against a simulated IVR tree.",
    )
    parser.add_argument("--tree", type=Path, default=DEFAULT_TREE, help="IVR tree JSON file")
    parser.add_argument(
        "--goal",
        action="append",
        help=(
            "call goal, e.g. 转人工 / 查话费; repeat for a chain "
            "(--goal 查话费 --goal 转人工) or use '查话费 → 转人工'"
        ),
    )
    parser.add_argument(
        "--goal-kind",
        choices=["auto", "handoff", "query"],
        default="auto",
        help="goal type; auto infers from text (single goal only)",
    )
    parser.add_argument(
        "--policy",
        choices=["rule", "llm"],
        default="rule",
        help="decision policy (llm needs LLM_API_KEY / LLM_BASE_URL / LLM_MODEL)",
    )
    parser.add_argument("--max-steps", type=int, default=40, help="hard loop guard")
    parser.add_argument("--json", action="store_true", help="print the decision log as JSON")
    args = parser.parse_args(argv)

    try:
        goals = build_goals(args.goal or ["转人工"], args.goal_kind)
    except ValueError as exc:
        parser.error(str(exc))

    try:
        policy = build_policy(args.policy, goals[0])
    except RuntimeError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    tree = json.loads(args.tree.read_text(encoding="utf-8"))
    session = Session(
        SimulatorTransport(tree),
        policy,
        max_steps=args.max_steps,
        goal=goals,
    )
    result = session.run()

    if args.policy == "llm":
        used_model = getattr(getattr(policy, "client", None), "last_model", None)
        if used_model:
            print(f"LLM model: {used_model}", file=sys.stderr)

    if args.json:
        payload = {
            "goal": result.goal,
            "goal_reached": result.goal_reached,
            "goals": result.goals,
            "reached_human": result.reached_human,
            "outcome": result.outcome,
            "result_text": result.result_text,
            "steps": result.steps,
            "elapsed_s": round(result.elapsed_s, 1),
            "summary": result.summary,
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
        print(f"\n{result.summary}")
        if len(result.goals) > 1:
            statuses = ", ".join(
                f'{goal["description"]}={goal["status"]}' for goal in result.goals
            )
            print(f"goal status: {statuses}")
        print(
            f"goal={result.goal} goal_reached={result.goal_reached} "
            f"outcome={result.outcome} reached_human={result.reached_human} "
            f"steps={result.steps} elapsed={result.elapsed_s:.1f}s"
        )

    return 0 if result.goal_reached else 1


if __name__ == "__main__":
    raise SystemExit(main())

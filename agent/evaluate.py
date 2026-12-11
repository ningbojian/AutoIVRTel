"""Run every bundled IVR tree and report navigation metrics."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .policy import RuleBasedPolicy
from .session import Session
from .simulator import SimulatorTransport
from .types import CallGoal, build_goals

TREES_DIR = Path(__file__).resolve().parent / "trees"


def evaluate_tree(path: Path, policy_factory, goals: list[CallGoal]) -> dict:
    tree = json.loads(path.read_text(encoding="utf-8"))
    session = Session(
        SimulatorTransport(tree), policy_factory(), max_steps=60, goal=goals
    )
    result = session.run()
    reasons = [
        record["reason"]
        for record in result.log
        if record["action_type"] in ("request_human", "handoff", "report", "speak")
    ]
    return {
        "tree": path.stem,
        "name": tree.get("name", path.stem),
        "goal": result.goal,
        "goal_reached": result.goal_reached,
        "goals": result.goals,
        "result_text": result.result_text,
        "outcome": result.outcome,
        "reached_human": result.reached_human,
        "steps": result.steps,
        "elapsed_s": round(result.elapsed_s, 1),
        "reasons": reasons,
    }


def render_markdown(rows: list[dict]) -> str:
    has_chain = any(len(row.get("goals", [])) > 1 for row in rows)
    header = "| IVR 树 | 目标 |"
    divider = "|---|---|"
    if has_chain:
        header += " 目标状态 |"
        divider += "---|"
    header += " 结果 | 目标达成 | 步数 | 模拟时长(s) | 关键动作 |"
    divider += "---|---|---|---|---|"
    lines = [header, divider]
    for row in rows:
        reached = "是" if row["goal_reached"] else "否"
        note = "; ".join(list(dict.fromkeys(row["reasons"]))[:2])
        status = ""
        if has_chain:
            status = "；".join(
                f'{goal["description"]}={goal["status"]}'
                for goal in row.get("goals", [])
            )
            status = f" {status} |"
        lines.append(
            f'| {row["tree"]} | {row["goal"]} |{status} {row["outcome"]} | '
            f'{reached} | {row["steps"]} | {row["elapsed_s"]:.1f} | {note} |'
        )
    reached = sum(1 for row in rows if row["goal_reached"])
    human = sum(1 for row in rows if row.get("reached_human"))
    total = len(rows) or 1
    lines.append("")
    lines.append(
        f"目标达成 {reached}/{len(rows)}（到达真人 {human}/{len(rows)}），平均步数 "
        f"{sum(row['steps'] for row in rows) / total:.1f}，平均模拟时长 "
        f"{sum(row['elapsed_s'] for row in rows) / total:.1f}s"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="autivrtel-eval",
        description="Evaluate the decision engine on every bundled IVR tree.",
    )
    parser.add_argument(
        "--policy", choices=["rule", "llm"], default="rule", help="decision policy"
    )
    parser.add_argument(
        "--goal",
        action="append",
        help="call goal; repeat or use '→' for a chain",
    )
    parser.add_argument(
        "--goal-kind",
        choices=["auto", "handoff", "query"],
        default="auto",
        help="goal type; auto infers from text (single goal only)",
    )
    parser.add_argument("--out", type=Path, help="write a markdown report")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)

    try:
        goals = build_goals(args.goal or ["转人工"], args.goal_kind)
    except ValueError as exc:
        parser.error(str(exc))

    if args.policy == "llm":
        try:
            from .llm import OpenAICompatibleClient
            from .policy import LLMPolicy

            client = OpenAICompatibleClient.from_env()
            factory = lambda: LLMPolicy(  # noqa: E731
                client,
                goal=goals[0].description,
                goal_kind=goals[0].kind,
            )
        except RuntimeError as exc:
            print(f"配置错误: {exc}", file=sys.stderr)
            return 2
    else:
        factory = lambda: RuleBasedPolicy(  # noqa: E731
            goal=goals[0].description, goal_kind=goals[0].kind
        )

    paths = sorted(TREES_DIR.glob("*.json"))
    if not paths:
        print(f"没有找到 IVR 树: {TREES_DIR}", file=sys.stderr)
        return 2

    rows = [evaluate_tree(path, factory, goals) for path in paths]

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        report = render_markdown(rows)
        print(report)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(report + "\n", encoding="utf-8")
            print(f"\nwritten to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

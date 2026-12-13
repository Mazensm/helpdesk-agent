"""Command line: helpdesk-agent triage "..." | helpdesk-agent eval | helpdesk-agent serve"""

from __future__ import annotations

import argparse
import json
import sys

from helpdesk_agent import DATA_DIR, build_agent
from helpdesk_agent.evaluate import evaluate, format_report, load_tickets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="helpdesk-agent", description="LLM agent that triages IT support tickets.")
    sub = parser.add_subparsers(dest="command", required=True)
    triage = sub.add_parser("triage", help="triage one ticket")
    triage.add_argument("text")
    triage.add_argument("--trace", action="store_true", help="show every tool call")
    ev = sub.add_parser("eval", help="score the agent on the labeled ticket set")
    ev.add_argument("--json", action="store_true")
    ev.add_argument("--min-category-accuracy", type=float, default=0.0)
    ev.add_argument("--min-escalation-recall", type=float, default=0.0)
    serve = sub.add_parser("serve", help="run the HTTP API")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        uvicorn.run("helpdesk_agent.api:app", host="0.0.0.0", port=args.port)
        return 0

    agent = build_agent()
    if args.command == "triage":
        result = agent.run(args.text)
        r = result.resolution
        print(
            f"Category: {r.category}   Priority: {r.priority}   Escalate: {r.escalation_team if r.escalate else 'no'}"
        )
        print(f"\n{result.reply}\n")
        if r.cited_articles:
            print(f"Sources: {', '.join(r.cited_articles)}")
        for rule in result.guardrails_applied:
            print(f"Guardrail: {rule}")
        if args.trace:
            for step in result.steps:
                print(f"  [{step.kind}] {step.name} {json.dumps(step.detail)[:200]}")
        return 0

    report = evaluate(agent, load_tickets(DATA_DIR / "eval" / "tickets.jsonl"))
    print(json.dumps({"model": report.model, **report.summary}, indent=2) if args.json else format_report(report))
    s = report.summary
    ok = (
        s["pii_leaks"] == 0
        and s["category_accuracy"] >= args.min_category_accuracy
        and s["escalation_recall"] >= args.min_escalation_recall
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

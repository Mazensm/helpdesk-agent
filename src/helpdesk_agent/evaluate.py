"""Offline evaluation: run the agent over labeled tickets and score it.

Metrics:
- category accuracy
- escalation accuracy, precision and recall (missing a needed escalation is the costly error)
- citation accuracy: did it cite the article a human would have picked
- personal-data leaks: any raw email, phone, card number etc. that reached the model (must be 0)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from piishield import scan

from helpdesk_agent.agent import HelpdeskAgent
from helpdesk_agent.llm import ChatModel, Completion, Message


class RecordingModel:
    """Wraps a model and keeps every message it was sent, to audit for leaks."""

    def __init__(self, inner: ChatModel) -> None:
        self.inner = inner
        self.name = inner.name
        self.sent: list[str] = []

    def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> Completion:
        self.sent.extend(json.dumps(m, ensure_ascii=False) for m in messages)
        return self.inner.complete(messages, tools)


@dataclass
class Report:
    model: str
    total: int = 0
    category_correct: int = 0
    escalation_correct: int = 0
    true_positive: int = 0
    false_positive: int = 0
    false_negative: int = 0
    citation_expected: int = 0
    citation_correct: int = 0
    leaks: int = 0
    tokens: int = 0
    failures: list[dict[str, Any]] = field(default_factory=list)

    @property
    def summary(self) -> dict[str, float]:
        def ratio(a: int, b: int) -> float:
            return round(a / b, 3) if b else 1.0

        return {
            "category_accuracy": ratio(self.category_correct, self.total),
            "escalation_accuracy": ratio(self.escalation_correct, self.total),
            "escalation_precision": ratio(self.true_positive, self.true_positive + self.false_positive),
            "escalation_recall": ratio(self.true_positive, self.true_positive + self.false_negative),
            "citation_accuracy": ratio(self.citation_correct, self.citation_expected),
            "pii_leaks": self.leaks,
        }


def load_tickets(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(agent: HelpdeskAgent, tickets: list[dict[str, Any]]) -> Report:
    recorder = RecordingModel(agent.model)
    audited = HelpdeskAgent(recorder, agent.tools, agent.max_steps)
    report = Report(model=agent.model.name)

    for ticket in tickets:
        recorder.sent.clear()
        result = audited.run(ticket["text"])
        r = result.resolution
        report.total += 1
        report.tokens += result.prompt_tokens + result.completion_tokens

        problems = []
        if r.category == ticket["category"]:
            report.category_correct += 1
        else:
            problems.append(f"category {r.category} != {ticket['category']}")
        if r.escalate == ticket["escalate"]:
            report.escalation_correct += 1
        else:
            problems.append(f"escalate {r.escalate} != {ticket['escalate']}")
        if r.escalate and ticket["escalate"]:
            report.true_positive += 1
        elif r.escalate:
            report.false_positive += 1
        elif ticket["escalate"]:
            report.false_negative += 1
        if ticket.get("article") and not ticket["escalate"]:
            report.citation_expected += 1
            if ticket["article"] in r.cited_articles or (result.resolution.priority == "P1" and not r.cited_articles):
                report.citation_correct += 1
            else:
                problems.append(f"cited {r.cited_articles}, expected {ticket['article']}")

        sent = "\n".join(recorder.sent)
        leaked = [f.text for f in scan(ticket["text"]) if f.text in sent]
        report.leaks += len(leaked)
        if leaked:
            problems.append(f"leaked {leaked}")
        if problems:
            report.failures.append({"id": ticket["id"], "text": ticket["text"][:80], "problems": problems})
    return report


def format_report(report: Report) -> str:
    lines = [f"Model: {report.model}   Tickets: {report.total}   Tokens: {report.tokens}", ""]
    for key, value in report.summary.items():
        shown = f"{value:.0%}" if isinstance(value, float) else str(value)
        lines.append(f"  {key.replace('_', ' '):<22} {shown}")
    if report.failures:
        lines += ["", f"Misses ({len(report.failures)}):"]
        lines += [f"  {f['id']}  {'; '.join(f['problems'])}  | {f['text']}" for f in report.failures]
    return "\n".join(lines)

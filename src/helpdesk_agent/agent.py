"""The agent loop: let the model call tools until it submits a resolution."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from helpdesk_agent import guardrails
from helpdesk_agent.llm import ChatModel, Message, ModelError
from helpdesk_agent.tools import FINAL_TOOL, Resolution, ToolBox, to_json

SYSTEM_PROMPT = """You are an IT service desk agent. For each ticket:
1. Search the knowledge base, and check service status if a specific service is mentioned.
2. Decide the category and priority:
   P1 = outage or many people blocked, P2 = one person fully blocked or a security concern,
   P3 = one person impaired but working, P4 = question or request.
3. If a knowledge base article solves it, write a short, friendly reply with the concrete steps
   and cite the article IDs. Never invent steps that aren't in an article.
4. Escalate when no article fits, when it needs admin access or a hardware swap, or when it
   might be a security incident.
Personal details appear as tokens like <EMAIL_1> or <PHONE_1>. Keep the tokens as they are.
Finish by calling submit_resolution exactly once."""


@dataclass
class Step:
    kind: str  # "tool" | "model_text" | "error" | "guardrail"
    name: str
    detail: Any
    ms: int = 0


@dataclass
class AgentResult:
    resolution: Resolution
    reply: str  # final reply with personal details restored, safe to send to the user
    steps: list[Step]
    guardrails_applied: list[str]
    redacted_counts: dict[str, int]
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    fallback: bool = False
    transcript: list[Message] = field(default_factory=list)


class HelpdeskAgent:
    def __init__(self, model: ChatModel, tools: ToolBox, max_steps: int = 6) -> None:
        self.model = model
        self.tools = tools
        self.max_steps = max_steps

    def run(self, ticket: str) -> AgentResult:
        safe_ticket, vault, counts = guardrails.pseudonymize(ticket)
        messages: list[Message] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": safe_ticket},
        ]
        steps: list[Step] = []
        usage = [0, 0]
        resolution: Resolution | None = None
        known_outage = False

        for _ in range(self.max_steps):
            started = time.perf_counter()
            try:
                completion = self.model.complete(messages, self.tools.schemas())
            except ModelError as exc:
                steps.append(Step("error", "model", str(exc)))
                break
            usage[0] += completion.prompt_tokens
            usage[1] += completion.completion_tokens
            messages.append(completion.as_message())

            if not completion.tool_calls:
                # The model answered in prose instead of submitting. Nudge it once per turn.
                steps.append(Step("model_text", "assistant", completion.content, _ms(started)))
                messages.append({"role": "user", "content": f"Please finish by calling {FINAL_TOOL}."})
                continue

            for call in completion.tool_calls:
                call_started = time.perf_counter()
                result, parsed = self.tools.call(call.name, call.arguments)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": to_json(result)})
                kind = "error" if "error" in result else "tool"
                steps.append(Step(kind, call.name, {"arguments": call.arguments, "result": result}, _ms(call_started)))
                if call.name == "check_service_status" and result.get("status") == "outage":
                    known_outage = True
                if call.name == FINAL_TOOL and isinstance(parsed, Resolution):
                    resolution = parsed
            if resolution is not None:
                break

        fallback = resolution is None
        if resolution is None:
            # Out of steps or the model failed: never drop a ticket, hand it to a person.
            resolution = Resolution(
                category="other",
                priority="P3",
                reply="Thanks for reaching out. A member of the IT team will follow up with you shortly.",
                escalate=True,
                escalation_team="service_desk_l2",
                reasoning="Agent could not reach a decision; escalated automatically.",
            )

        final, applied = guardrails.enforce(resolution, ticket, known_outage=known_outage)
        for rule in applied:
            steps.append(Step("guardrail", "policy", rule))
        cited = [a for a in final.cited_articles if self.tools.kb.get(a) is not None]
        if cited != final.cited_articles:
            steps.append(Step("guardrail", "policy", "removed citations to articles that don't exist"))
            final.cited_articles = cited

        return AgentResult(
            resolution=final,
            reply=vault.restore(final.reply),
            steps=steps,
            guardrails_applied=applied,
            redacted_counts=counts,
            model=self.model.name,
            prompt_tokens=usage[0],
            completion_tokens=usage[1],
            fallback=fallback,
            transcript=messages,
        )


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)

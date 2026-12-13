"""HTTP API. Run with: uvicorn helpdesk_agent.api:app"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from helpdesk_agent import __version__, build_agent

app = FastAPI(title="helpdesk-agent", version=__version__)
agent = build_agent()


class TicketIn(BaseModel):
    text: str = Field(
        min_length=3, max_length=5000, examples=["My VPN keeps disconnecting every few minutes since this morning."]
    )


_DEMO = (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def demo() -> str:
    """A small page for trying the agent in a browser."""
    return _DEMO


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": agent.model.name, "version": __version__}


@app.post("/triage")
def triage(ticket: TicketIn) -> dict[str, Any]:
    result = agent.run(ticket.text)
    return {
        "category": result.resolution.category,
        "priority": result.resolution.priority,
        "escalate": result.resolution.escalate,
        "escalation_team": result.resolution.escalation_team,
        "reply": result.reply,
        "cited_articles": result.resolution.cited_articles,
        "reasoning": result.resolution.reasoning,
        "guardrails_applied": result.guardrails_applied,
        "personal_data_redacted": result.redacted_counts,
        "trace": [asdict(s) for s in result.steps],
        "model": result.model,
        "usage": {"prompt_tokens": result.prompt_tokens, "completion_tokens": result.completion_tokens},
    }

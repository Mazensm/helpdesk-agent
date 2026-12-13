"""Tools the agent can call. Each has a JSON schema (sent to the model) and a pydantic model
that validates arguments before anything runs, so a malformed call becomes an error message
the model can recover from rather than an exception."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from helpdesk_agent.knowledge import KnowledgeBase

Category = Literal["account_access", "network_vpn", "email", "hardware", "software", "security", "other"]
Priority = Literal["P1", "P2", "P3", "P4"]
Team = Literal["service_desk_l2", "security", "network", "hardware_depot"]


class SearchArgs(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    k: int = Field(default=3, ge=1, le=8)


class StatusArgs(BaseModel):
    service: str = Field(min_length=2, max_length=40)


class Resolution(BaseModel):
    """The agent's final answer. Submitting it ends the run."""

    category: Category
    priority: Priority
    reply: str = Field(
        min_length=10, max_length=2000, description="Message to send to the person who filed the ticket."
    )
    cited_articles: list[str] = Field(
        default_factory=list, description="IDs of knowledge base articles the reply relies on."
    )
    escalate: bool = Field(description="True if a human needs to handle this.")
    escalation_team: Team | None = None
    reasoning: str = Field(default="", max_length=1000, description="One or two sentences for the human reviewer.")


# Stand-in for a real status page. In production this would be an HTTP call.
SERVICE_STATUS: dict[str, dict[str, str]] = {
    "vpn": {"status": "operational", "message": ""},
    "email": {"status": "operational", "message": ""},
    "teams": {"status": "degraded", "message": "Some users see delayed chat messages. Calls are unaffected."},
    "wifi": {"status": "operational", "message": ""},
    "sso": {"status": "operational", "message": ""},
    "printing": {"status": "outage", "message": "The print server in Building B is down. Expected fix by 3 PM."},
}

FINAL_TOOL = "submit_resolution"


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    run: Callable[[Any], dict[str, Any]]

    def schema(self) -> dict[str, Any]:
        parameters = self.args.model_json_schema()
        parameters.pop("title", None)
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": parameters},
        }


class ToolBox:
    def __init__(self, kb: KnowledgeBase, status: dict[str, dict[str, str]] | None = None) -> None:
        self.kb = kb
        self.status = SERVICE_STATUS if status is None else status
        self.tools = {
            t.name: t
            for t in [
                Tool(
                    "search_knowledge_base",
                    "Search IT help articles. Use before answering any how-to question.",
                    SearchArgs,
                    self._search,
                ),
                Tool(
                    "check_service_status",
                    f"Current status of a service. Known services: {', '.join(self.status)}.",
                    StatusArgs,
                    self._status,
                ),
                Tool(
                    FINAL_TOOL,
                    "Submit the final triage decision and the reply to the user. Call exactly once, last.",
                    Resolution,
                    lambda r: r.model_dump(),
                ),
            ]
        }

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self.tools.values()]

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[dict[str, Any], BaseModel | None]:
        """Runs a tool. Returns (result for the model, validated args) - errors are results too."""
        tool = self.tools.get(name)
        if tool is None:
            return {"error": f"unknown tool {name!r}. Available: {sorted(self.tools)}"}, None
        if "__invalid_json__" in arguments:
            return {"error": "arguments were not valid JSON; send a JSON object matching the schema"}, None
        try:
            parsed = tool.args.model_validate(arguments)
        except ValidationError as exc:
            problems = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
            return {"error": "invalid arguments", "problems": problems}, None
        return tool.run(parsed), parsed

    def _search(self, args: SearchArgs) -> dict[str, Any]:
        hits = self.kb.search(args.query, args.k)
        return {
            "results": [
                {"id": h.article.id, "title": h.article.title, "score": h.score, "summary": h.article.summary}
                for h in hits
            ]
        }

    def _status(self, args: StatusArgs) -> dict[str, Any]:
        key = args.service.lower().replace("-", "").replace(" ", "")
        info = self.status.get(key)
        if info is None:
            return {"service": args.service, "status": "unknown", "known_services": sorted(self.status)}
        return {"service": key, **info}


def to_json(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)

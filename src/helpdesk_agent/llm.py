"""Chat model clients.

The agent talks to models through one small interface, `ChatModel.complete`, using the
OpenAI tool-calling message format. That format is also spoken by Azure OpenAI, Ollama,
vLLM and most hosted models, so one HTTP client covers them all. `RuleBasedModel` is an
offline baseline that needs no API key, and `ScriptedModel` drives tests.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

Message = dict[str, Any]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""


@dataclass
class Completion:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def as_message(self) -> Message:
        """The assistant message to append to the conversation, in OpenAI format."""
        message: Message = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.raw_arguments or json.dumps(c.arguments)},
                }
                for c in self.tool_calls
            ]
        return message


class ChatModel(Protocol):
    name: str

    def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> Completion: ...


class ModelError(RuntimeError):
    pass


class OpenAICompatibleModel:
    """OpenAI, Azure OpenAI, Ollama and other OpenAI-compatible chat completion APIs."""

    def __init__(
        self,
        *,
        url: str,
        model: str | None,
        headers: dict[str, str],
        name: str,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.url = url
        self.model = model
        self.name = name
        self._client = httpx.Client(headers=headers, timeout=timeout, transport=transport)

    @classmethod
    def openai(
        cls, api_key: str, model: str = "gpt-4o-mini", base_url: str = "https://api.openai.com/v1", **kw: Any
    ) -> OpenAICompatibleModel:
        return cls(
            url=f"{base_url.rstrip('/')}/chat/completions",
            model=model,
            headers={"Authorization": f"Bearer {api_key}"},
            name=f"openai:{model}",
            **kw,
        )

    @classmethod
    def azure(
        cls, endpoint: str, api_key: str, deployment: str, api_version: str = "2024-10-21", **kw: Any
    ) -> OpenAICompatibleModel:
        # Azure routes by deployment name in the URL, and authenticates with an api-key header.
        return cls(
            url=f"{endpoint.rstrip('/')}/openai/deployments/{deployment}/chat/completions?api-version={api_version}",
            model=None,
            headers={"api-key": api_key},
            name=f"azure:{deployment}",
            **kw,
        )

    @classmethod
    def ollama(
        cls, model: str = "llama3.1", base_url: str = "http://localhost:11434/v1", **kw: Any
    ) -> OpenAICompatibleModel:
        return cls(
            url=f"{base_url.rstrip('/')}/chat/completions", model=model, headers={}, name=f"ollama:{model}", **kw
        )

    def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> Completion:
        body: dict[str, Any] = {"messages": messages, "tools": tools, "tool_choice": "auto", "temperature": 0}
        if self.model:
            body["model"] = self.model
        try:
            response = self._client.post(self.url, json=body)
        except httpx.HTTPError as exc:
            raise ModelError(f"could not reach the model: {exc}") from exc
        if response.status_code >= 400:
            raise ModelError(f"model returned HTTP {response.status_code}: {response.text[:300]}")
        data = response.json()
        message = data["choices"][0]["message"]
        calls = []
        for raw in message.get("tool_calls") or []:
            arguments_text = raw["function"].get("arguments") or "{}"
            try:
                arguments = json.loads(arguments_text)
            except json.JSONDecodeError:
                # Keep going: the agent reports the bad JSON back to the model so it can retry.
                arguments = {"__invalid_json__": arguments_text}
            calls.append(ToolCall(raw["id"], raw["function"]["name"], arguments, arguments_text))
        usage = data.get("usage") or {}
        return Completion(
            content=message.get("content"),
            tool_calls=calls,
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
        )


class ScriptedModel:
    """Replays a fixed list of completions (or functions of the conversation). For tests."""

    name = "scripted"

    def __init__(self, steps: list[Completion | Callable[[list[Message]], Completion]]) -> None:
        self.steps = list(steps)
        self.seen: list[list[Message]] = []

    def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> Completion:
        self.seen.append([dict(m) for m in messages])
        if not self.steps:
            return Completion(content="I have nothing more to add.")
        step = self.steps.pop(0)
        return step(messages) if callable(step) else step


CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "security": ("phish", "suspicious", "scam", "hacked", "malware", "virus", "ransom", "clicked a link", "gift card"),
    "account_access": (
        "password",
        "locked out",
        "lockout",
        "mfa",
        "authenticator",
        "2fa",
        "sign in",
        "log in",
        "login",
        "can't access my account",
    ),
    "network_vpn": ("vpn", "wifi", "wi-fi", "internet", "network", "connect"),
    "email": ("email", "outlook", "mailbox", "calendar", "inbox"),
    "hardware": ("laptop", "printer", "monitor", "keyboard", "mouse", "battery", "screen", "dock", "headset"),
    "software": ("install", "license", "update", "crash", "teams", "zoom", "excel", "app", "software", "disk", "slow"),
}
SERVICES = ("vpn", "email", "teams", "wifi", "sso", "printing")


class RuleBasedModel:
    """Deterministic keyword baseline that follows the same tool protocol as an LLM.

    It lets the whole system (API, eval, Docker image) run with no API key, and gives the
    evaluation an honest baseline to compare real models against.
    """

    name = "rule-based"

    def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> Completion:
        ticket = next((m["content"] for m in messages if m["role"] == "user"), "") or ""
        text = ticket.lower()
        results = [m for m in messages if m["role"] == "tool"]
        if not results:
            calls = [ToolCall("call_search", "search_knowledge_base", {"query": ticket[:500], "k": 3})]
            service = next((s for s in SERVICES if s in text.replace("wi-fi", "wifi")), None)
            if service:
                calls.append(ToolCall("call_status", "check_service_status", {"service": service}))
            return Completion(content=None, tool_calls=calls)

        category = next((c for c, words in CATEGORY_KEYWORDS.items() if any(w in text for w in words)), "other")
        names = {c["id"]: c["function"]["name"] for m in messages for c in m.get("tool_calls") or []}
        outputs = {names.get(m["tool_call_id"]): json.loads(m["content"]) for m in results}
        search = outputs.get("search_knowledge_base", {})
        status = outputs.get("check_service_status", {})
        hits = [h for h in search.get("results", []) if h["score"] >= 2.0]
        outage = status.get("status") == "outage"
        escalate = category in ("security", "other") or not hits
        priority = "P1" if outage else "P2" if category == "security" else "P3"
        if outage:
            reply = f"We're aware of an ongoing {status['service']} outage and engineers are working on it. {status.get('message', '')}".strip()
        elif hits:
            reply = f'This looks like a known issue. Please follow "{hits[0]["title"]}": {hits[0]["summary"]}'
        else:
            reply = "Thanks for reaching out. I've passed this to a specialist who will follow up shortly."
        team = "security" if category == "security" else "service_desk_l2"
        args = {
            "category": category,
            "priority": priority,
            "reply": reply,
            "cited_articles": [hits[0]["id"]] if hits and not outage else [],
            "escalate": escalate,
            "escalation_team": team if escalate else None,
            "reasoning": "keyword baseline",
        }
        return Completion(content=None, tool_calls=[ToolCall("call_submit", "submit_resolution", args)])


def model_from_env(env: dict[str, str] | None = None) -> ChatModel:
    env = dict(os.environ if env is None else env)
    provider = env.get("MODEL_PROVIDER", "rule").lower()
    if provider == "openai":
        return OpenAICompatibleModel.openai(
            env["OPENAI_API_KEY"],
            env.get("OPENAI_MODEL", "gpt-4o-mini"),
            env.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        )
    if provider == "azure":
        return OpenAICompatibleModel.azure(
            env["AZURE_OPENAI_ENDPOINT"], env["AZURE_OPENAI_API_KEY"], env["AZURE_OPENAI_DEPLOYMENT"]
        )
    if provider == "ollama":
        return OpenAICompatibleModel.ollama(
            env.get("OLLAMA_MODEL", "llama3.1"), env.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
        )
    if provider == "rule":
        return RuleBasedModel()
    raise ValueError(f"unknown MODEL_PROVIDER {provider!r}; use rule, openai, azure or ollama")

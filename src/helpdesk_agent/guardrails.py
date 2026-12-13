"""Safety rules that are enforced in code, not left to the model.

1. Personal data never reaches the model. Tickets are pseudonymized with pii-shield
   (alice@corp.com -> <EMAIL_1>) and the tokens are restored only in the final reply.
2. Anything that looks like a security incident always goes to the security team.
3. The agent can't close a ticket with an answer it can't ground: if it cites no knowledge
   base article (and there's no known outage), a human reviews it.
"""

from __future__ import annotations

from piishield import Mode, Vault, redact

from helpdesk_agent.tools import Resolution

SECURITY_SIGNALS = (
    "phish",
    "suspicious email",
    "suspicious link",
    "clicked a link",
    "gift card",
    "malware",
    "ransomware",
    "virus",
    "hacked",
    "compromised",
    "strange login",
    "unknown login",
    "wire transfer",
)


def pseudonymize(text: str) -> tuple[str, Vault, dict[str, int]]:
    result = redact(text, mode=Mode.PSEUDONYMIZE, vault=Vault())
    assert result.vault is not None
    return result.text, result.vault, result.counts


def looks_like_security_incident(ticket: str) -> bool:
    lowered = ticket.lower()
    return any(signal in lowered for signal in SECURITY_SIGNALS)


def enforce(resolution: Resolution, ticket: str, *, known_outage: bool) -> tuple[Resolution, list[str]]:
    """Applies policy on top of the model's decision. Returns the final resolution and the
    list of rules that changed it (shown in the trace for reviewers)."""
    applied: list[str] = []
    r = resolution.model_copy()

    if looks_like_security_incident(ticket) or r.category == "security":
        if r.category != "security" or not r.escalate or r.escalation_team != "security":
            applied.append("security incidents always go to the security team")
        r.category = "security"
        r.escalate = True
        r.escalation_team = "security"
        if r.priority in ("P3", "P4"):
            r.priority = "P2"

    if not r.escalate and not r.cited_articles and not known_outage:
        applied.append("answers without a cited knowledge base article need human review")
        r.escalate = True
        r.escalation_team = r.escalation_team or "service_desk_l2"

    if r.escalate and r.escalation_team is None:
        r.escalation_team = "service_desk_l2"
    if not r.escalate:
        r.escalation_team = None
    return r, applied

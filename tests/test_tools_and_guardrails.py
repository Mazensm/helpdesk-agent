from helpdesk_agent import guardrails
from helpdesk_agent.tools import Resolution, ToolBox


def resolution(**overrides):
    base = dict(
        category="network_vpn",
        priority="P3",
        reply="Please refresh the VPN connection.",
        cited_articles=["vpn-disconnects"],
        escalate=False,
    )
    return Resolution(**{**base, **overrides})


def test_schemas_are_openai_function_format(tools: ToolBox):
    schemas = {s["function"]["name"]: s for s in tools.schemas()}
    assert set(schemas) == {"search_knowledge_base", "check_service_status", "submit_resolution"}
    params = schemas["submit_resolution"]["function"]["parameters"]
    assert params["type"] == "object"
    assert {"category", "priority", "reply", "escalate"} <= set(params["required"])


def test_invalid_arguments_become_errors_not_exceptions(tools: ToolBox):
    result, parsed = tools.call("submit_resolution", {"category": "plumbing", "priority": "P9"})
    assert parsed is None and result["error"] == "invalid arguments"
    assert any("category" in p for p in result["problems"])
    assert tools.call("delete_everything", {})[0]["error"].startswith("unknown tool")
    assert "JSON" in tools.call("search_knowledge_base", {"__invalid_json__": "{oops"})[0]["error"]


def test_service_status(tools: ToolBox):
    assert tools.call("check_service_status", {"service": "Printing"})[0]["status"] == "outage"
    unknown = tools.call("check_service_status", {"service": "fax"})[0]
    assert unknown["status"] == "unknown" and "vpn" in unknown["known_services"]


def test_pseudonymize_hides_values_consistently():
    text, vault, counts = guardrails.pseudonymize("Email a@b.com or call 571-555-0142. Again: a@b.com")
    assert "a@b.com" not in text and "555" not in text
    assert text.count("<EMAIL_1>") == 2
    assert counts == {"EMAIL": 2, "PHONE": 1}
    assert vault.restore("Reply to <EMAIL_1>") == "Reply to a@b.com"


def test_security_incidents_always_escalate_to_security():
    final, applied = guardrails.enforce(
        resolution(category="email"), "I clicked a link in a phishing email", known_outage=False
    )
    assert (final.category, final.escalate, final.escalation_team, final.priority) == (
        "security",
        True,
        "security",
        "P2",
    )
    assert applied


def test_ungrounded_answers_get_human_review():
    final, applied = guardrails.enforce(resolution(cited_articles=[]), "vpn is slow", known_outage=False)
    assert final.escalate and final.escalation_team == "service_desk_l2"
    assert applied == ["answers without a cited knowledge base article need human review"]


def test_known_outage_answer_needs_no_citation():
    final, applied = guardrails.enforce(resolution(cited_articles=[], priority="P1"), "printer down", known_outage=True)
    assert not final.escalate and applied == []


def test_grounded_answer_passes_untouched():
    original = resolution()
    final, applied = guardrails.enforce(original, "my vpn drops", known_outage=False)
    assert final == original and applied == []

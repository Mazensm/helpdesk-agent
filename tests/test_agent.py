import json

from helpdesk_agent.agent import HelpdeskAgent
from helpdesk_agent.llm import Completion, ModelError, RuleBasedModel, ScriptedModel, ToolCall

SUBMIT = {
    "category": "network_vpn",
    "priority": "P3",
    "reply": "Hi! Refresh the connection in GlobalProtect. I'll email <EMAIL_1> if it continues.",
    "cited_articles": ["vpn-disconnects"],
    "escalate": False,
}


def call(name, args, id="c1"):
    return Completion(content=None, tool_calls=[ToolCall(id, name, args)])


def test_happy_path_search_then_submit(tools):
    model = ScriptedModel(
        [call("search_knowledge_base", {"query": "vpn drops"}), call("submit_resolution", SUBMIT, "c2")]
    )
    result = HelpdeskAgent(model, tools).run("VPN keeps dropping. I'm sam@corp.com")
    assert result.resolution.category == "network_vpn" and not result.resolution.escalate
    assert [s.name for s in result.steps] == ["search_knowledge_base", "submit_resolution"]
    # The model only ever saw the pseudonym; the user gets their real address back.
    assert "sam@corp.com" not in json.dumps(model.seen)
    assert result.reply.endswith("I'll email sam@corp.com if it continues.")


def test_tool_results_are_fed_back_with_matching_ids(tools):
    model = ScriptedModel(
        [call("search_knowledge_base", {"query": "vpn"}, "abc"), call("submit_resolution", SUBMIT, "def")]
    )
    HelpdeskAgent(model, tools).run("vpn")
    second_turn = model.seen[1]
    assert second_turn[2]["tool_calls"][0]["id"] == "abc"
    assert second_turn[3]["role"] == "tool" and second_turn[3]["tool_call_id"] == "abc"
    assert json.loads(second_turn[3]["content"])["results"][0]["id"] == "vpn-disconnects"


def test_recovers_from_invalid_arguments(tools):
    bad = {**SUBMIT, "priority": "urgent"}
    model = ScriptedModel([call("submit_resolution", bad), call("submit_resolution", SUBMIT, "c2")])
    result = HelpdeskAgent(model, tools).run("vpn")
    assert result.steps[0].kind == "error"
    assert result.resolution.priority == "P3" and not result.fallback


def test_prose_answer_gets_nudged(tools):
    model = ScriptedModel([Completion(content="Try restarting."), call("submit_resolution", SUBMIT)])
    result = HelpdeskAgent(model, tools).run("vpn")
    assert model.seen[1][-1] == {"role": "user", "content": "Please finish by calling submit_resolution."}
    assert not result.fallback


def test_runs_out_of_steps_and_escalates(tools):
    looping = [call("search_knowledge_base", {"query": "x y"}, f"c{i}") for i in range(10)]
    result = HelpdeskAgent(ScriptedModel(looping), tools, max_steps=3).run("weird problem")
    assert result.fallback and result.resolution.escalate
    assert len(result.steps) == 3


def test_model_outage_escalates_instead_of_crashing(tools):
    class Broken:
        name = "broken"

        def complete(self, messages, tools):
            raise ModelError("HTTP 503")

    result = HelpdeskAgent(Broken(), tools).run("vpn")
    assert result.fallback and result.resolution.escalate and result.steps[0].kind == "error"


def test_hallucinated_citations_are_removed(tools):
    model = ScriptedModel(
        [call("submit_resolution", {**SUBMIT, "cited_articles": ["vpn-disconnects", "made-up-article"]})]
    )
    result = HelpdeskAgent(model, tools).run("vpn")
    assert result.resolution.cited_articles == ["vpn-disconnects"]


def test_guardrail_overrides_model_on_phishing(tools):
    model = ScriptedModel([call("submit_resolution", {**SUBMIT, "category": "email"})])
    result = HelpdeskAgent(model, tools).run("Got a phishing email asking for gift cards")
    assert result.resolution.escalation_team == "security"
    assert any(s.kind == "guardrail" for s in result.steps)


def test_rule_based_model_handles_outage(tools):
    result = HelpdeskAgent(RuleBasedModel(), tools).run("Printing is broken for everyone on our floor")
    assert result.resolution.priority == "P1"
    assert "outage" in result.reply

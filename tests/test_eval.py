from helpdesk_agent import DATA_DIR, build_agent
from helpdesk_agent.evaluate import evaluate, format_report, load_tickets
from helpdesk_agent.llm import RuleBasedModel


def test_eval_set_is_well_formed():
    tickets = load_tickets(DATA_DIR / "eval" / "tickets.jsonl")
    assert len(tickets) >= 30
    assert len({t["id"] for t in tickets}) == len(tickets)
    articles = {p.stem for p in (DATA_DIR / "kb").glob("*.md")}
    assert all(t["article"] in articles for t in tickets if t["article"])


def test_baseline_never_leaks_personal_data_and_meets_floor():
    report = evaluate(build_agent(RuleBasedModel()), load_tickets(DATA_DIR / "eval" / "tickets.jsonl"))
    s = report.summary
    assert s["pii_leaks"] == 0
    # Regression floor for the keyword baseline. LLM providers are evaluated separately.
    assert s["category_accuracy"] >= 0.75
    assert s["escalation_precision"] >= 0.9
    assert "category accuracy" in format_report(report)

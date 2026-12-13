# helpdesk-agent

**An LLM agent that triages and answers IT support tickets, with tools, retrieval, guardrails, and an evaluation harness.**

![CI](https://github.com/Mazensm/helpdesk-agent/actions/workflows/ci.yml/badge.svg) ![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue) ![mypy strict](https://img.shields.io/badge/mypy-strict-informational) ![Azure](https://img.shields.io/badge/deploy-Azure%20Container%20Apps-0078D4)

**Live demo:** https://helpdesk-agent.nicemoss-0895a555.northcentralus.azurecontainerapps.io (running on Azure Container Apps)

IT service desks spend much of their day on the same twenty questions: password resets, VPN drops, a full mailbox. This agent reads a ticket, searches the knowledge base, checks service status, and then either answers with steps grounded in a real article or hands the ticket to the right human team with a priority. It never sends personal data to the model.

```
$ helpdesk-agent triage "My VPN keeps disconnecting every few minutes. You can text me at 571-555-0142."
Category: network_vpn   Priority: P3   Escalate: no

This looks like a known issue. Please follow "VPN disconnects or won't connect": Open GlobalProtect,
click the gear icon, choose Refresh Connection, and reconnect. ...

Sources: vpn-disconnects
```

## How it works

```
ticket ──► pii-shield: pseudonymize personal data  (sam@corp.com -> <EMAIL_1>)
              │
              ▼
        ┌─ agent loop (max 6 steps) ────────────────────────────────────┐
        │  LLM ──tool call──► search_knowledge_base  (BM25 over articles)│
        │   ▲                 check_service_status                       │
        │   └──tool result──  submit_resolution  (validated with pydantic)│
        └────────────────────────────────────────────────────────────────┘
              │
              ▼
        guardrails enforced in code ──► restore personal data in reply ──► API response + full trace
```

- **Tool calling** uses the OpenAI function-calling format, so one client works with **OpenAI, Azure OpenAI, and Ollama** (local models). A deterministic rule-based model speaks the same protocol, so everything runs, and is tested, with no API key.
- **Retrieval** is a small BM25 implementation over Markdown articles (no vector database needed at this size). Answers must cite article IDs, and citations to articles that don't exist are stripped.
- **Validated actions.** Every tool's arguments are checked with pydantic. A bad call (wrong enum, invalid JSON, unknown tool) goes back to the model as an error it can fix, instead of crashing the run.
- **Never drops a ticket.** If the model fails, loops, or runs out of steps, the ticket is escalated to a person automatically.

## Guardrails (enforced in code, not left to the prompt)

1. **Personal data never reaches the model.** Emails, phone numbers, card numbers, SSNs and secrets are replaced with consistent tokens by [pii-shield](https://github.com/Mazensm/pii-shield) and restored only in the final reply. The evaluation audits every message sent to the model for leaks.
2. **Security incidents always go to the security team** at P2 or higher, even if the model says otherwise.
3. **No ungrounded answers.** If the agent closes a ticket without citing an article (and there's no known outage), a human reviews it.

## Evaluation

`helpdesk-agent eval` runs the agent over 30 labeled tickets and scores it. CI runs it on every push.

```
Model: rule-based   Tickets: 30

  category accuracy      80%
  escalation accuracy    83%
  escalation precision   100%
  escalation recall      55%
  citation accuracy      100%
  pii leaks              0
```

These numbers are for the keyword **baseline**, which is the floor a real model has to beat. Its weak spot is escalation recall: it can't tell that "my screen is cracked" needs a hardware swap. That gap is exactly what an LLM closes. Run the same eval with a model:

```bash
MODEL_PROVIDER=openai OPENAI_API_KEY=sk-... helpdesk-agent eval
MODEL_PROVIDER=ollama OLLAMA_MODEL=llama3.1 helpdesk-agent eval      # free, local
```

## Run it

```bash
pip install -e ".[dev]"
helpdesk-agent triage "I clicked a link in a weird email and typed my password" --trace
helpdesk-agent serve                     # http://localhost:8000/docs
docker build -t helpdesk-agent . && docker run -p 8000:8000 helpdesk-agent
```

**Deploy to Azure Container Apps** with one command: see [docs/DEPLOY_AZURE.md](docs/DEPLOY_AZURE.md).

| Variable | Meaning |
| --- | --- |
| `MODEL_PROVIDER` | `rule` (default), `openai`, `azure`, or `ollama` |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | OpenAI (default model `gpt-4o-mini`) |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT` | Azure OpenAI |
| `OLLAMA_MODEL`, `OLLAMA_BASE_URL` | Local models through Ollama |

## API

`POST /triage` with `{"text": "..."}` returns the category, priority, escalation decision, reply, citations, the guardrails that fired, counts of redacted personal data, and a step-by-step trace of every tool call. `GET /health` reports the model in use.

## Project layout

```
src/helpdesk_agent/
  agent.py        agent loop, fallbacks, trace
  llm.py          OpenAI / Azure / Ollama client, rule-based baseline, scripted test model
  tools.py        tool schemas, pydantic validation, the Resolution contract
  knowledge.py    BM25 retrieval
  guardrails.py   PII pseudonymization and code-enforced policy
  evaluate.py     labeled-ticket evaluation with leak auditing
  api.py, cli.py  FastAPI service and command line
  data/           knowledge base articles and the evaluation set
tests/            30 tests: loop control, error recovery, guardrails, HTTP clients (mocked), API, eval
```

## Tests and quality

Pytest covers tool-call round trips, invalid-argument recovery, step limits, model outages, hallucinated citations, guardrail overrides, OpenAI and Azure request formats (mocked HTTP), the API, and an evaluation regression floor. The code is type-checked with `mypy --strict` and linted with ruff. CI runs on Python 3.11 to 3.13, builds the Docker image, and smoke-tests the running container.

## License

MIT © Mazen Mohammed

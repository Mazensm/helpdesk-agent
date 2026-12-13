import json

import httpx
import pytest
from fastapi.testclient import TestClient

from helpdesk_agent.llm import ModelError, OpenAICompatibleModel, RuleBasedModel, model_from_env


def fake_api(captured, reply):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=reply)

    return httpx.MockTransport(handler)


REPLY = {
    "choices": [
        {
            "message": {
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "search_knowledge_base", "arguments": '{"query": "vpn"}'},
                    }
                ],
            }
        }
    ],
    "usage": {"prompt_tokens": 120, "completion_tokens": 15},
}


def test_openai_request_and_response():
    captured = []
    model = OpenAICompatibleModel.openai("sk-test", "gpt-4o-mini", transport=fake_api(captured, REPLY))
    completion = model.complete([{"role": "user", "content": "hi"}], [{"type": "function"}])
    request = captured[0]
    assert str(request.url) == "https://api.openai.com/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test"
    body = json.loads(request.content)
    assert body["model"] == "gpt-4o-mini" and body["temperature"] == 0 and body["tools"]
    assert completion.tool_calls[0].arguments == {"query": "vpn"}
    assert (completion.prompt_tokens, completion.completion_tokens) == (120, 15)


def test_azure_uses_deployment_url_and_api_key_header():
    captured = []
    model = OpenAICompatibleModel.azure(
        "https://myres.openai.azure.com/", "key123", "gpt4o", transport=fake_api(captured, REPLY)
    )
    model.complete([], [])
    request = captured[0]
    assert str(request.url).startswith(
        "https://myres.openai.azure.com/openai/deployments/gpt4o/chat/completions?api-version="
    )
    assert request.headers["api-key"] == "key123"
    assert "model" not in json.loads(request.content)


def test_bad_json_arguments_are_kept_for_the_agent_to_report():
    bad = json.loads(json.dumps(REPLY))
    bad["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = "{not json"
    model = OpenAICompatibleModel.openai("k", transport=fake_api([], bad))
    assert model.complete([], []).tool_calls[0].arguments == {"__invalid_json__": "{not json"}


def test_http_errors_raise_model_error():
    transport = httpx.MockTransport(lambda r: httpx.Response(429, text="rate limited"))
    with pytest.raises(ModelError, match="429"):
        OpenAICompatibleModel.openai("k", transport=transport).complete([], [])


def test_model_from_env():
    assert isinstance(model_from_env({}), RuleBasedModel)
    assert model_from_env({"MODEL_PROVIDER": "openai", "OPENAI_API_KEY": "k"}).name == "openai:gpt-4o-mini"
    assert model_from_env({"MODEL_PROVIDER": "ollama"}).name == "ollama:llama3.1"
    with pytest.raises(ValueError):
        model_from_env({"MODEL_PROVIDER": "nope"})


def test_api_triage_and_health():
    from helpdesk_agent.api import app

    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"
    home = client.get("/")
    assert home.status_code == 200 and "Triage ticket" in home.text
    body = client.post("/triage", json={"text": "My VPN keeps disconnecting. Reach me at kim@corp.com"}).json()
    assert body["category"] == "network_vpn"
    assert body["personal_data_redacted"] == {"EMAIL": 1}
    assert body["trace"][0]["name"] == "search_knowledge_base"
    assert client.post("/triage", json={"text": ""}).status_code == 422

import json

import httpx
import pytest

from backend import insights
from backend.config import Settings

AGGREGATES = {
    "metrics": {"completed": 4, "successful": 2, "average_latency_ms": 150, "uptime": 50},
    "previous_average_latency_ms": 90,
}


@pytest.mark.parametrize("action", ["service_logs", "Invented root cause and 900 failures"])
def test_gemini_choices_are_grounded_and_keep_key_out_of_payload(monkeypatch, action):
    def response(request):
        payload = json.loads(request.content)
        assert request.headers["x-goog-api-key"] == "test-key"
        assert "test-key" not in request.content.decode()
        assert payload["generationConfig"]["responseMimeType"] == "application/json"
        selection = json.dumps({"focus": "latency", "actions": [action]})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": selection}]}}]})

    original = httpx.Client
    monkeypatch.setattr(insights.httpx, "Client", lambda **kwargs: original(
        transport=httpx.MockTransport(response), **kwargs,
    ))
    summarize = insights.get_insight_provider(Settings(gemini_api_key="test-key", gemini_model="test-model"))
    if action != "service_logs":
        with pytest.raises(insights.ProviderUnavailable):
            summarize(AGGREGATES)
    else:
        result = summarize(AGGREGATES)
        assert result.startswith("Successful checks averaged 150 ms.")
        assert "2 of 4 recorded checks succeeded" in result
        assert "Review service logs" in result

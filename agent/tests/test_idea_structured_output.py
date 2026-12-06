"""Test the Ideas model output contract through a mocked OpenAI-compatible endpoint."""

import json
from uuid import uuid4

import httpx
import pytest
from backend.ideas import GateUnavailable, IdeaCapture, IdeaEnrichment, checks, enrichment
from langchain_openai import ChatOpenAI

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("module", "schema", "output"),
    [
        (enrichment, "IdeaEnrichment", {"caption": "Skiing in Hakuba"}),
        (checks, "PromptInjectionVerdict", {"injection": False}),
        (checks, "PromptInjectionVerdict", {"injection": None}),
    ],
)
async def test_ideas_send_a_json_schema_and_consume_typed_output(
    monkeypatch: pytest.MonkeyPatch, module, schema: str, output: dict
) -> None:
    """The real adapter sends the expected schema and parses its response."""

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        output_format = payload["response_format"]
        assert output_format["type"] == "json_schema"
        assert output_format["json_schema"]["name"] == schema
        assert payload["messages"][0]["role"] == "system"
        return httpx.Response(
            200,
            json={
                "id": "example",
                "created": 1,
                "model": "lfm3:1.7b",
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": json.dumps(output)},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        model = ChatOpenAI(
            model="lfm3:1.7b",
            base_url="http://ollama.example.test/v1",
            api_key="test-key",
            http_async_client=client,
        )
        monkeypatch.setattr(module, "create_chat_model", lambda **_: model)
        if module is enrichment:
            capture = IdeaCapture(
                capture_id=uuid4(), kind="link", source_url="https://example.test/hakuba"
            )
            assert await enrichment.enrich_capture(capture, "Skiing in Hakuba") == IdeaEnrichment(
                caption="Skiing in Hakuba"
            )
        else:
            verdict = await checks.LocalPromptInjectionJudge().is_injection("Hakuba", [])
            assert verdict is output["injection"]


async def test_classifier_leaves_capture_quarantined_when_structured_output_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A structured response failure reaches the existing queue retry path."""
    from unittest.mock import AsyncMock, Mock

    from langchain_core.exceptions import OutputParserException

    structured = Mock(ainvoke=AsyncMock(side_effect=OutputParserException("invalid response")))
    monkeypatch.setattr(
        checks,
        "create_chat_model",
        lambda **_: Mock(with_structured_output=Mock(return_value=structured)),
    )
    with pytest.raises(GateUnavailable):
        await checks.LocalPromptInjectionJudge().is_injection("Hakuba", [])

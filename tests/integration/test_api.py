import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from sre_assistant.agent.schemas import RunbookAnswer
from sre_assistant.api.app import app


class FakeChatModel(GenericFakeChatModel):
    """Returns the messages you give it, in order."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> FakeChatModel:  # noqa: ANN401
        return self


@pytest.mark.integration
def test_stream_with_real_search(test_collection: str, monkeypatch: pytest.MonkeyPatch) -> None:
    model = FakeChatModel(
        messages=iter(
            [
                AIMessage(
                    "",
                    tool_calls=[
                        {
                            "name": "search_runbooks",
                            "args": {"query": "PaymentsAuthFailureRateHigh is firing"},
                            "id": "c1",
                        }
                    ],
                ),
                AIMessage(
                    "",
                    tool_calls=[
                        {
                            "name": "RunbookAnswer",
                            "args": RunbookAnswer(
                                decision="answered", answer="answer", citations=["RB-04"]
                            ).model_dump(),
                            "id": "final",
                        }
                    ],
                ),
            ]
        )
    )

    def get_chat_model() -> FakeChatModel:
        return model

    monkeypatch.setattr("sre_assistant.api.app.get_chat_model", get_chat_model)
    monkeypatch.setattr(
        "sre_assistant.api.request_log.uuid4", lambda: uuid.UUID("12345678-1234-4678-9234-567812345678")
    )
    with TestClient(app) as client:
        response = client.post("/ask/stream", json={"question": "Test question"})
        assert response.status_code == 200

        content_header = response.headers.get("content-type")
        assert content_header is not None
        assert content_header.startswith("text/event-stream")

        events = response.text.split("\n\n")

        assert events[0] == 'event: search\ndata: {"query": "PaymentsAuthFailureRateHigh is firing"}'
        assert events[1] == 'event: results\ndata: {"doc_ids": ["RB-04"]}'
        event_4 = events[2].split("\n")
        event_4_data = event_4[1].split("data: ")[1]
        event_4_data_json = json.loads(event_4_data)
        assert event_4_data_json["decision"] == "answered"
        assert event_4_data_json["answer"] == "answer"
        assert event_4_data_json["citations"] == ["RB-04"]
        assert event_4_data_json["searches"] == ["PaymentsAuthFailureRateHigh is firing"]
        assert event_4_data_json["request_id"] == "12345678-1234-4678-9234-567812345678"
        assert event_4_data_json["latency_ms"] >= 0

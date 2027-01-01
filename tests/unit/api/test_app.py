import json
import uuid
from collections.abc import AsyncGenerator, Callable, Iterator
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from langchain_core.callbacks import BaseCallbackHandler

from sre_assistant.agent.agent import Agent
from sre_assistant.agent.schemas import RunbookAnswer, StreamEvent
from sre_assistant.api.app import app

fixed_uuid = uuid.UUID("12345678-1234-4678-9234-567812345678")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr("sre_assistant.api.app.build_agent", Mock(return_value="agent"))
    monkeypatch.setattr("sre_assistant.api.app.setup_tracing", Mock(return_value="callback"))
    monkeypatch.setattr("sre_assistant.api.request_log.uuid4", lambda: fixed_uuid)
    with TestClient(app) as client:
        yield client


@pytest.mark.unit
def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"message": "API is running"}


def assert_is_uuid4(val: str) -> None:
    assert isinstance(val, str), f"Expected str, got {type(val).__name__}"
    try:
        uuid_obj = uuid.UUID(val, version=4)
    except ValueError:
        pytest.fail(f"{val!r} is not a valid UUID")

    assert str(uuid_obj) == val.lower(), f"{val!r} is not a canonical UUIDv4"


@pytest.mark.unit
def test_ask_returns_answer(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    answer = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-02"])
    ask = AsyncMock(return_value=(answer, ["first", "second"], ["RB-02"], 1))
    monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
    response = client.post("/ask", json={"question": "Test question"})

    assert response.status_code == 200
    json = response.json()
    assert_is_uuid4(json["request_id"])
    assert json["decision"] == "answered"
    assert json["answer"] == "Use 900MiB"
    assert json["citations"] == ["RB-02"]
    assert json["searches"] == ["first", "second"]
    assert json["latency_ms"] >= 0


@pytest.mark.unit
def test_ask_refused_is_200(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    answer = RunbookAnswer(decision="refused", answer="No answer", citations=[])
    ask = AsyncMock(return_value=(answer, ["first"], [], 1))
    monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
    response = client.post("/ask", json={"question": "Test question"})

    assert response.status_code == 200
    json = response.json()
    assert_is_uuid4(json["request_id"])
    assert json["decision"] == "refused"
    assert json["answer"] == "No answer"
    assert json["citations"] == []
    assert json["searches"] == ["first"]
    assert json["latency_ms"] >= 0


@pytest.mark.unit
def test_ask_only_whitespace_question_is_422(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    answer = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-01"])
    ask = AsyncMock(return_value=(answer, ["first"], ["RB-01"], 1))
    monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
    response = client.post("/ask", json={"question": "   "})

    assert response.status_code == 422
    ask.assert_not_called()


@pytest.mark.unit
def test_ask_long_question_is_422(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    answer = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-01"])
    ask = AsyncMock(return_value=(answer, ["first"], ["RB-01"], 1))
    monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
    response = client.post("/ask", json={"question": "Test question" * 200})

    assert response.status_code == 422
    ask.assert_not_called()


@pytest.mark.unit
def test_ask_agent_failure_is_503(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ask = AsyncMock(side_effect=ConnectionError("secret-host"))
    monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
    response = client.post("/ask", json={"question": "Test question"})

    assert response.status_code == 503
    assert "secret-host" not in response.text


@pytest.mark.unit
def test_ask_passes_tracing_callbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sre_assistant.api.app.build_agent", Mock(return_value="agent"))
    tracing = Mock(return_value=["callback"])
    monkeypatch.setattr("sre_assistant.api.app.setup_tracing", tracing)
    with TestClient(app) as client:
        answer = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-01"])
        ask = AsyncMock(return_value=(answer, ["first"], ["RB-01"], 1))
        monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)

        response = client.post("/ask", json={"question": "Test question"})

        assert response.status_code == 200
        tracing.assert_called_once()
        ask.assert_called_once_with("agent", "Test question", ["callback"])


def mock_stream_answer(
    events: list[StreamEvent | Exception],
) -> Callable[[Agent, str, list[BaseCallbackHandler] | None], AsyncGenerator[StreamEvent]]:
    async def stream_answer(
        agent: Agent, query: str, callbacks: list[BaseCallbackHandler] | None = None
    ) -> AsyncGenerator[StreamEvent]:
        for e in events:
            if isinstance(e, StreamEvent):
                yield e
            else:
                raise e

    return stream_answer


@pytest.mark.unit
def test_stream_returns_events_in_order(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    event_list: list[StreamEvent | Exception] = [
        StreamEvent(type="search", data={"query": "s1"}),
        StreamEvent(type="results", data={"doc_ids": ["RB-01"]}),
        StreamEvent(type="search", data={"query": "s2"}),
        StreamEvent(type="results", data={"doc_ids": ["RB-01", "RB-02"]}),
        StreamEvent(
            type="final",
            data={
                "decision": "answered",
                "answer": "answer",
                "citations": ["RB-01", "RB-02"],
                "searches": ["s1", "s2"],
            },
        ),
    ]
    monkeypatch.setattr("sre_assistant.api.app.stream_answer", mock_stream_answer(event_list))
    response = client.post("/ask/stream", json={"question": "Test question"})

    assert response.status_code == 200
    content_header = response.headers.get("content-type")
    assert content_header is not None
    assert content_header.startswith("text/event-stream")
    events = response.text.split("\n\n")
    assert events[0] == 'event: search\ndata: {"query": "s1"}'
    assert events[1] == 'event: results\ndata: {"doc_ids": ["RB-01"]}'
    assert events[2] == 'event: search\ndata: {"query": "s2"}'
    assert events[3] == 'event: results\ndata: {"doc_ids": ["RB-01", "RB-02"]}'
    event_4 = events[4].split("\n")
    event_4_data = event_4[1].split("data: ")[1]
    event_4_data_json = json.loads(event_4_data)
    assert event_4_data_json["decision"] == "answered"
    assert event_4_data_json["answer"] == "answer"
    assert event_4_data_json["citations"] == ["RB-01", "RB-02"]
    assert event_4_data_json["searches"] == ["s1", "s2"]
    assert event_4_data_json["request_id"] == str(fixed_uuid)
    assert event_4_data_json["latency_ms"] >= 0


@pytest.mark.unit
def test_stream_failure_sends_error_event(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    event_list: list[StreamEvent | Exception] = [
        StreamEvent(type="search", data={"query": "s1"}),
        ConnectionError("secret-host"),
    ]
    monkeypatch.setattr("sre_assistant.api.app.stream_answer", mock_stream_answer(event_list))

    response = client.post("/ask/stream", json={"question": "Test question"})

    assert response.status_code == 200
    content_header = response.headers.get("content-type")
    assert content_header is not None
    assert content_header.startswith("text/event-stream")
    events = response.text.split("\n\n")
    assert events[0] == 'event: search\ndata: {"query": "s1"}'
    assert (
        events[1]
        == 'event: error\ndata: {"detail": "The assistant is unavailable. Request id: ' + str(fixed_uuid) + '"}'
    )


@pytest.mark.unit
def test_stream_only_whitespace_question_is_422(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    event_list: list[StreamEvent | Exception] = []
    monkeypatch.setattr("sre_assistant.api.app.stream_answer", mock_stream_answer(event_list))

    response = client.post("/ask/stream", json={"question": "   "})

    assert response.status_code == 422


@pytest.mark.unit
def test_stream_long_question_is_422(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    event_list: list[StreamEvent | Exception] = []
    monkeypatch.setattr("sre_assistant.api.app.stream_answer", mock_stream_answer(event_list))

    response = client.post("/ask/stream", json={"question": "Test question" * 200})

    assert response.status_code == 422


@pytest.mark.unit
def test_agent_is_built_once(monkeypatch: pytest.MonkeyPatch) -> None:
    build_agent = Mock(return_value="agent")
    monkeypatch.setattr("sre_assistant.api.app.build_agent", build_agent)
    monkeypatch.setattr("sre_assistant.api.app.setup_tracing", Mock(return_value="callback"))
    monkeypatch.setattr("sre_assistant.api.request_log.uuid4", lambda: fixed_uuid)
    with TestClient(app) as client:
        answer = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-02"])
        ask = AsyncMock(return_value=(answer, ["first", "second"], ["RB-02"], 1))
        monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
        _ = client.post("/ask", json={"question": "Test question"})
        _ = client.post("/ask", json={"question": "Test question"})
        build_agent.assert_called_once()


@pytest.mark.unit
def test_request_is_logged_as_json(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    answer = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-02"])
    ask = AsyncMock(return_value=(answer, ["first", "second"], ["RB-02"], 1))
    monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
    monkeypatch.setattr("sre_assistant.api.request_log.uuid4", uuid.uuid4)
    response = client.post("/ask", json={"question": "A new unique query to ask"})

    records = [r for r in caplog.records if r.name == "sre_assistant.api"]
    assert len(records) == 1
    record = records[0]
    assert record.levelname == "INFO"
    assert "A new unique query to ask" not in record.message

    log = json.loads(records[0].message)
    assert log["level"] == "INFO"
    assert log["request_id"] == response.json()["request_id"]
    assert log["path"] == "/ask"
    assert log["status"] == 200
    assert log["decision"] == "answered"
    assert log["searches"] == 1
    assert log["error"] is None
    assert log["latency_ms"] >= 0


@pytest.mark.unit
def test_failure_is_logged_ask(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ask = AsyncMock(side_effect=ConnectionError("secret-host"))
    monkeypatch.setattr("sre_assistant.api.app.answer_question", ask)
    response = client.post("/ask", json={"question": "Test question"})

    assert response.status_code == 503

    records = [r for r in caplog.records if r.name == "sre_assistant.api"]
    assert len(records) == 1
    record = records[0]
    assert record.levelname == "ERROR"

    log = json.loads(records[0].message)
    assert log["level"] == "ERROR"
    assert log["request_id"] == str(fixed_uuid)
    assert log["path"] == "/ask"
    assert log["status"] == 503
    assert log["decision"] is None
    assert log["searches"] == 0
    assert log["error"] == "ConnectionError('secret-host')"
    assert log["latency_ms"] >= 0


@pytest.mark.unit
def test_failure_is_logged_stream(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    event_list: list[StreamEvent | Exception] = [
        StreamEvent(type="search", data={"query": "s1"}),
        ConnectionError("secret-host"),
    ]
    monkeypatch.setattr("sre_assistant.api.app.stream_answer", mock_stream_answer(event_list))

    response = client.post("/ask/stream", json={"question": "Test question"})
    assert response.status_code == 200

    records = [r for r in caplog.records if r.name == "sre_assistant.api"]
    assert len(records) == 1
    record = records[0]
    assert record.levelname == "ERROR"

    log = json.loads(record.message)
    assert log["level"] == "ERROR"
    assert log["request_id"] == str(fixed_uuid)
    assert log["path"] == "/ask/stream"
    assert log["status"] == 503
    assert log["decision"] is None
    assert log["searches"] == 0
    assert log["error"] == "ConnectionError('secret-host')"
    assert log["latency_ms"] >= 0


@pytest.mark.unit
def test_stream_request_is_logged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    event_list: list[StreamEvent | Exception] = [
        StreamEvent(type="search", data={"query": "s1"}),
        StreamEvent(type="search", data={"query": "s2"}),
        StreamEvent(type="results", data={"doc_ids": ["RB-01", "RB-02"]}),
        StreamEvent(
            type="final",
            data={
                "decision": "answered",
                "answer": "answer",
                "citations": ["RB-01", "RB-02"],
                "searches": ["s1", "s2"],
            },
        ),
    ]
    stream = Mock(side_effect=mock_stream_answer(event_list))
    monkeypatch.setattr("sre_assistant.api.app.stream_answer", stream)
    response = client.post("/ask/stream", json={"question": "Test question"})

    assert response.status_code == 200

    records = [r for r in caplog.records if r.name == "sre_assistant.api"]
    assert len(records) == 1
    record = records[0]
    assert record.levelname == "INFO"

    log = json.loads(record.message)
    assert log["level"] == "INFO"
    assert log["request_id"] == str(fixed_uuid)
    assert log["path"] == "/ask/stream"
    assert log["status"] == 200
    assert log["decision"] == "answered"
    assert log["searches"] == 1
    assert log["error"] is None
    assert log["latency_ms"] >= 0

    stream.assert_called_once_with("agent", "Test question", "callback")

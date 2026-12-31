import asyncio
from typing import Any

import pytest
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig

from sre_assistant.agent.agent import answer_question, build_agent, stream_answer
from sre_assistant.agent.exceptions import AgentException
from sre_assistant.agent.schemas import RunbookAnswer

Result = tuple[Document, float]


class MockVectorStore:
    def __init__(self, results: list[Result]) -> None:
        self.results = results
        self.requested_k: int | None = None
        self.searches = 0

    def similarity_search_with_score(self, query: str, k: int) -> list[Result]:
        self.requested_k = k
        self.searches += 1
        return self.results[:k]


class FakeChatModel(GenericFakeChatModel):
    """Returns the messages you give it, in order."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> FakeChatModel:  # noqa: ANN401
        return self


class FakeFormatterModel:
    """Pretends to be the model that turns plain text into a RunbookAnswer."""

    def __init__(self, answer: RunbookAnswer) -> None:
        self.answer = answer
        self.calls: list[Any] = []

    def with_structured_output(self, schema: Any, **kwargs: Any) -> FakeFormatterModel:  # noqa: ANN401
        return self

    async def ainvoke(self, messages: Any, config: RunnableConfig) -> RunbookAnswer:  # noqa: ANN401
        self.calls.append(messages)
        return self.answer


def search_call(query: str, call_id: str = "s1") -> AIMessage:
    """The model decides to search."""
    return AIMessage("", tool_calls=[{"name": "search_runbooks", "args": {"query": query}, "id": call_id}])


def final_answer(answer: RunbookAnswer) -> AIMessage:
    """The model gives its final answer."""
    return AIMessage("", tool_calls=[{"name": "RunbookAnswer", "args": answer.model_dump(), "id": "final"}])


def make_store(*doc_ids: str) -> MockVectorStore:
    return MockVectorStore(
        [(Document(page_content="text", metadata={"doc_id": d, "chunk_index": 0}), 0.5) for d in doc_ids]
    )


@pytest.mark.unit
def test_answer_question_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store("RB-02", "PM-07")
    formatter = FakeFormatterModel(RunbookAnswer(decision="answered", answer="formatter", citations=[]))
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    monkeypatch.setattr("sre_assistant.agent.agent.get_chat_model", lambda: formatter)
    expected = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-02"])
    model = FakeChatModel(messages=iter([search_call("GOMEMLIMIT 1Gi"), final_answer(expected)]))

    answer, queries, found, search_count = asyncio.run(
        answer_question(build_agent(model), "What GOMEMLIMIT should I use?")
    )

    assert answer == expected
    assert queries == ["GOMEMLIMIT 1Gi"]
    assert sorted(found) == ["PM-07", "RB-02"]
    assert formatter.calls == []
    assert search_count == 1


@pytest.mark.unit
def test_answer_question_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store()
    formatter = FakeFormatterModel(RunbookAnswer(decision="answered", answer="formatter", citations=[]))
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    monkeypatch.setattr("sre_assistant.agent.agent.get_chat_model", lambda: formatter)
    expected = RunbookAnswer(decision="refused", answer="Nothing found in kb", citations=[])
    model = FakeChatModel(messages=iter([search_call("Unrelated question"), final_answer(expected)]))

    answer, queries, found, search_count = asyncio.run(answer_question(build_agent(model), "Unrelated question"))
    assert answer == expected
    assert queries == ["Unrelated question"]
    assert found == []
    assert formatter.calls == []
    assert search_count == 0


@pytest.mark.unit
def test_answer_question_plain_text_reply_uses_formatter(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = RunbookAnswer(decision="answered", answer="Use 900MiB", citations=["RB-02"])
    formatter = FakeFormatterModel(expected)

    monkeypatch.setattr("sre_assistant.agent.agent.get_chat_model", lambda: formatter)
    agent = build_agent(model=FakeChatModel(messages=iter([AIMessage("Use 900MiB")])))

    answer, _, _, _ = asyncio.run(answer_question(agent, "What GOMEMLIMIT should I use?"))

    assert answer == expected
    assert len(formatter.calls) == 1
    assert formatter.calls[0][1].content == "Use 900MiB"
    assert formatter.calls[0][-1].type == "human"


@pytest.mark.unit
def test_answer_question_search_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store("RB-09")
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    refused = RunbookAnswer(decision="refused", answer="Nothing found", citations=[])
    script = [search_call("one", "s1"), search_call("two", "s2"), search_call("three", "s3"), final_answer(refused)]
    model = FakeChatModel(messages=iter(script))

    answer, _, _, search_count = asyncio.run(answer_question(build_agent(model, run_limit=2), "Question"))

    assert answer == refused
    assert store.searches == 2
    assert search_count == 2


@pytest.mark.unit
def test_answer_question_search_count(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store("RB-09")
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    refused = RunbookAnswer(decision="refused", answer="Nothing found", citations=[])
    script = [search_call("one", "s1"), search_call("two", "s2"), final_answer(refused)]
    model = FakeChatModel(messages=iter(script))

    answer, queries, _, search_count = asyncio.run(answer_question(build_agent(model, run_limit=1), "Question"))

    assert answer == refused
    assert store.searches == 1
    assert len(queries) == 2
    assert search_count == 1


@pytest.mark.unit
def test__answer_question_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    formatter = FakeChatModel(messages=iter("test"))
    store = make_store("DOC-1")
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    monkeypatch.setattr("sre_assistant.agent.agent.get_chat_model", lambda: formatter)
    model = FakeChatModel(messages=iter([AIMessage("test")]))

    with pytest.raises(AgentException):
        asyncio.run(answer_question(build_agent(model, run_limit=2), "Question"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_sends_events_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store("RB-09")
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    answered = RunbookAnswer(decision="answered", answer="answer", citations=["RB-09"])
    script = [search_call("one", "s1"), final_answer(answered)]
    model = FakeChatModel(messages=iter(script))

    i = 1
    async for c in stream_answer(build_agent(model), "query"):
        if i == 1:
            assert c.type == "search"
            assert c.data == {"query": "one"}
        elif i == 2:
            assert c.type == "results"
            assert c.data == {"doc_ids": ["RB-09"]}
        else:
            assert c.type == "final"
            assert c.data == {"decision": "answered", "answer": "answer", "citations": ["RB-09"], "searches": ["one"]}
        i += 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_sends_every_search(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store("RB-09", "RB-10")
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    answered = RunbookAnswer(decision="answered", answer="answer", citations=["RB-09", "RB-10"])
    script = [search_call("one", "s1"), search_call("two", "s2"), final_answer(answered)]
    model = FakeChatModel(messages=iter(script))

    i = 1
    async for c in stream_answer(build_agent(model), "query"):
        if i == 1:
            assert c.type == "search"
            assert c.data == {"query": "one"}
        elif i == 2:
            assert c.type == "results"
            assert c.data == {"doc_ids": ["RB-09", "RB-10"]}
        elif i == 3:
            assert c.type == "search"
            assert c.data == {"query": "two"}
        elif i == 4:
            assert c.type == "results"
            assert c.data == {"doc_ids": ["RB-09", "RB-10"]}
        else:
            assert c.type == "final"
            assert c.data == {
                "decision": "answered",
                "answer": "answer",
                "citations": ["RB-09", "RB-10"],
                "searches": ["one", "two"],
            }
        i += 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_blocked_search_has_no_results(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store("RB-09")
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    answered = RunbookAnswer(decision="answered", answer="answer", citations=["RB-09"])
    script = [search_call("one", "s1"), search_call("two", "s2"), final_answer(answered)]
    model = FakeChatModel(messages=iter(script))

    i = 1
    async for c in stream_answer(build_agent(model, run_limit=1), "query"):
        if i == 1:
            assert c.type == "search"
            assert c.data == {"query": "one"}
        elif i == 2:
            assert c.type == "results"
            assert c.data == {"doc_ids": ["RB-09"]}
        elif i == 3:
            assert c.type == "search"
            assert c.data == {"query": "two"}
        else:
            assert c.type == "final"
            assert c.data == {
                "decision": "answered",
                "answer": "answer",
                "citations": ["RB-09"],
                "searches": ["one", "two"],
            }
        i += 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_plain_text_reply_uses_formatter(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = RunbookAnswer(decision="answered", answer="answer", citations=["RB-09"])
    formatter = FakeFormatterModel(expected)

    monkeypatch.setattr("sre_assistant.agent.agent.get_chat_model", lambda: formatter)
    agent = build_agent(model=FakeChatModel(messages=iter([AIMessage("Use 900MiB")])))

    async for c in stream_answer(agent, "query"):
        assert c.type == "final"
        assert c.data == {"decision": "answered", "answer": "answer", "citations": ["RB-09"], "searches": []}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_final_matches_answer_question(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store("RB-09")
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    answered = RunbookAnswer(decision="answered", answer="answer", citations=["RB-09"])
    script = [search_call("one", "s1"), final_answer(answered)]
    model = FakeChatModel(messages=iter(script))

    final: dict[str, Any] | None = None
    async for c in stream_answer(build_agent(model), "query"):
        if c.type == "final":
            final = c.data

    model_2 = FakeChatModel(messages=iter(script))
    answer, queries, _, _ = await answer_question(build_agent(model_2), "query")
    assert final is not None
    assert answer.decision == final["decision"]
    assert answer.answer == final["answer"]
    assert answer.citations == final["citations"]
    assert queries == final["searches"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_invalid_answer_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    formatter = FakeChatModel(messages=iter([AIMessage("Invalid answer")]))

    monkeypatch.setattr("sre_assistant.agent.agent.get_chat_model", lambda: formatter)
    agent = build_agent(model=FakeChatModel(messages=iter([AIMessage("Use 900MiB")])))

    with pytest.raises(AgentException, match="Agent returned an invalid response"):
        _ = [c async for c in stream_answer(agent, "query")]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_skips_search_without_query(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store()
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    answered = RunbookAnswer(decision="answered", answer="answer", citations=[])
    script = [AIMessage("", tool_calls=[{"name": "search_runbooks", "args": {}, "id": "s1"}]), final_answer(answered)]
    model = FakeChatModel(messages=iter(script))

    async for c in stream_answer(build_agent(model), "query"):
        assert c.type == "final"
        assert c.data == {"decision": "answered", "answer": "answer", "citations": [], "searches": []}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stream_empty_results(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store()
    monkeypatch.setattr("sre_assistant.retrieval.tools._store", lambda: store)
    answered = RunbookAnswer(decision="answered", answer="answer", citations=[])
    script = [search_call("one", "s1"), final_answer(answered)]
    model = FakeChatModel(messages=iter(script))

    i = 1
    async for c in stream_answer(build_agent(model), "query"):
        if i == 1:
            assert c.type == "search"
            assert c.data == {"query": "one"}
        elif i == 2:
            assert c.type == "results"
            assert c.data == {"doc_ids": []}
        else:
            assert c.type == "final"
            assert c.data == {"decision": "answered", "answer": "answer", "citations": [], "searches": ["one"]}
        i += 1

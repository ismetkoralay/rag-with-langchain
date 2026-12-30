import asyncio
from typing import Any

import pytest

from sre_assistant.evals.judges import (
    Claim,
    CorrectnessVerdict,
    FaithfulnessVerdict,
    judge_correctness,
    judge_faithfulness,
)


class FakeJudge:
    """Returns the verdicts you give it, in order. Raises the ones that are exceptions."""

    def __init__(self, *verdicts: Any) -> None:  # noqa: ANN401
        self.verdicts = list(verdicts)
        self.calls: list[Any] = []

    def with_structured_output(self, schema: Any, **kwargs: Any) -> FakeJudge:  # noqa: ANN401
        return self

    async def ainvoke(self, messages: Any) -> Any:  # noqa: ANN401
        self.calls.append(messages)
        verdict = self.verdicts.pop(0)
        if isinstance(verdict, Exception):
            raise verdict
        return verdict


@pytest.mark.unit
def test_judge_faithfulness_returns_verdict() -> None:
    verdict = FaithfulnessVerdict(claims=[Claim(claim="claim", evidence="evidence", supported=True)])
    llm = FakeJudge(verdict)

    res = asyncio.run(judge_faithfulness(llm, "case_id", "question", "answer", "context"))  # type: ignore
    assert res == verdict


@pytest.mark.unit
def test_judge_faithfulness_calls_has_all_inputs() -> None:
    verdict = FaithfulnessVerdict(claims=[Claim(claim="claim", evidence="evidence", supported=True)])
    llm = FakeJudge(verdict)

    asyncio.run(judge_faithfulness(llm, "case_id", "question", "answer", "context"))  # type: ignore
    call = llm.calls[0][-1].content
    assert "question" in call
    assert "answer" in call
    assert "context" in call


@pytest.mark.unit
def test_judge_faithfulness_empty_claims_raises() -> None:
    llm = FakeJudge(FaithfulnessVerdict(claims=[]))

    with pytest.raises(ValueError, match="no claims"):
        asyncio.run(judge_faithfulness(llm, "case_id", "question", "answer", "context"))  # type: ignore


@pytest.mark.unit
def test_judge_faithfulness_wrong_type_raises() -> None:
    llm = FakeJudge(None)

    with pytest.raises(TypeError, match="did not return"):
        asyncio.run(judge_faithfulness(llm, "case_id", "question", "answer", "context"))  # type: ignore[arg-type]


@pytest.mark.unit
def test_judge_correctness_returns_verdict() -> None:
    verdict = CorrectnessVerdict(reason="reason", score=2)
    llm = FakeJudge(verdict)

    res = asyncio.run(judge_correctness(llm, "case_id", "question", "answer", "reference"))  # type: ignore
    assert res == verdict


@pytest.mark.unit
def test_judge_correctness_calls_has_all_inputs() -> None:
    verdict = CorrectnessVerdict(reason="reason", score=2)
    llm = FakeJudge(verdict)

    asyncio.run(judge_correctness(llm, "case_id", "question", "answer", "reference"))  # type: ignore
    call = llm.calls[0][-1].content
    assert "question" in call
    assert "answer" in call
    assert "reference" in call


@pytest.mark.unit
def test_judge_correctness_wrong_type_raises() -> None:
    llm = FakeJudge(None)

    with pytest.raises(TypeError, match="did not return"):
        asyncio.run(judge_correctness(llm, "case_id", "question", "answer", "reference"))  # type: ignore[arg-type]

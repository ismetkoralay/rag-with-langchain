import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from sre_assistant.evals.judges import Claim, CorrectnessVerdict, FaithfulnessVerdict
from sre_assistant.evals.run_evals import run_judge_items

RUN_EVALS = "sre_assistant.evals.run_evals"


@pytest.mark.integration
def test_judge_gets_the_context_from_the_real_search(
    test_collection: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The search is real, only the judge model is fake."""
    case = {
        "id": "q001",
        "slice": "single_doc",
        "decision": "answered",
        "answer": "answer",
        "expected_doc_ids": ["RB-04"],
        "queries": ["PaymentsAuthFailureRateHigh is firing"],
        "searches": 1,
        "found_doc_ids": ["RB-04"],
    }
    wrong_case = {**case, "id": "q002", "found_doc_ids": ["RB-99"]}
    run_dir = tmp_path / "agent_runs" / "test_run"
    run_dir.mkdir(parents=True)
    (run_dir / "items.jsonl").write_text(f"{json.dumps(case)}\n{json.dumps(wrong_case)}\n")

    verdict = FaithfulnessVerdict(claims=[Claim(claim="claim", evidence="evidence", supported=True)])
    faithfulness = AsyncMock(return_value=verdict)
    monkeypatch.setattr(f"{RUN_EVALS}.REPORTS_DIR", tmp_path)
    monkeypatch.setattr(f"{RUN_EVALS}.get_judge_model", Mock())
    monkeypatch.setattr(f"{RUN_EVALS}.judge_faithfulness", faithfulness)
    monkeypatch.setattr(
        f"{RUN_EVALS}.judge_correctness", AsyncMock(return_value=CorrectnessVerdict(reason="reason", score=5))
    )

    golden = {"question": "question", "reference_answer": "reference"}
    df = asyncio.run(run_judge_items("test_run", {"q001": golden, "q002": golden}))

    faithfulness.assert_awaited_once()
    assert "[RB-04]" in faithfulness.call_args.args[-1]  # the context
    assert df["error"].isna().tolist() == [True, False]
    assert "Incorrect context for q002" in df["error"][1]

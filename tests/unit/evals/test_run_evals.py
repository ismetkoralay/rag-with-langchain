import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pandas as pd
import pytest

from sre_assistant.evals.judges import Claim, CorrectnessVerdict, FaithfulnessVerdict
from sre_assistant.evals.run_evals import load_golden_set, main, run_judge, run_judge_items, summarize_judge

RUN_EVALS = "sre_assistant.evals.run_evals"
RUN_NAME = "test_run"

JudgeItems = Callable[..., pd.DataFrame]


def make_case(case_id: str, **changes: Any) -> dict[str, Any]:  # noqa: ANN401
    """One line of an agent run's items.jsonl."""
    case = {
        "id": case_id,
        "slice": "single_doc",
        "decision": "answered",
        "answer": "Use 900MiB",
        "expected_doc_ids": ["RB-02"],
        "queries": ["memory limit"],
        "searches": 1,
        "found_doc_ids": ["RB-02"],
    }
    return {**case, **changes}


def faithfulness(*supported: bool) -> FaithfulnessVerdict:
    """A verdict with one claim per value: claim 0, claim 1, ..."""
    return FaithfulnessVerdict(
        claims=[Claim(claim=f"claim {i}", evidence="evidence", supported=s) for i, s in enumerate(supported)]
    )


def correctness(score: Any) -> CorrectnessVerdict:  # noqa: ANN401
    return CorrectnessVerdict(reason="reason", score=score)


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Mock:
    mock = Mock()
    mock.invoke.return_value = "[RB-02] text"
    monkeypatch.setattr(f"{RUN_EVALS}.search_runbooks", mock)
    monkeypatch.setattr(f"{RUN_EVALS}.REPORTS_DIR", tmp_path)
    return mock


@pytest.fixture
def judge_items(search: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> JudgeItems:
    """Runs run_judge_items on the given cases. The fake judges return the given results, in order."""

    def _judge_items(cases: list[dict[str, Any]], faithful: list[Any], correct: list[Any]) -> pd.DataFrame:
        run_dir = tmp_path / "agent_runs" / RUN_NAME
        run_dir.mkdir(parents=True)
        (run_dir / "items.jsonl").write_text("\n".join(json.dumps(c) for c in cases))

        monkeypatch.setattr(f"{RUN_EVALS}.get_judge_model", Mock())
        monkeypatch.setattr(f"{RUN_EVALS}.judge_faithfulness", AsyncMock(side_effect=faithful))
        monkeypatch.setattr(f"{RUN_EVALS}.judge_correctness", AsyncMock(side_effect=correct))

        golden_set = {c["id"]: {"question": "question", "reference_answer": "reference"} for c in cases}
        return asyncio.run(run_judge_items(RUN_NAME, golden_set))

    return _judge_items


@pytest.fixture
def judged_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AsyncMock:
    """Replaces the judging and git, so run_judge only saves files, under tmp_path."""
    df = pd.DataFrame([{"id": "q001", "slice": "single_doc", "correctness": 4, "faithfulness": 1, "error": None}])
    items = AsyncMock(return_value=df)
    monkeypatch.setattr(f"{RUN_EVALS}.run_judge_items", items)
    monkeypatch.setattr(f"{RUN_EVALS}.REPORTS_DIR", tmp_path)
    monkeypatch.setattr(f"{RUN_EVALS}.subprocess.run", Mock(return_value=Mock(stdout="abc123\n")))
    return items


@pytest.fixture
def golden_set_path(tmp_path: Path) -> str:
    path = tmp_path / "golden_set.jsonl"
    path.write_text('{"id": "q001", "question": "first"}\n\n{"id": "q002", "question": "second"}\n')
    return str(path)


@pytest.mark.unit
def test_load_golden_set_by_id_and_skips_empty_lines(golden_set_path: str) -> None:
    golden_set = load_golden_set(golden_set_path)

    assert list(golden_set) == ["q001", "q002"]
    assert golden_set["q002"]["question"] == "second"


@pytest.mark.unit
def test_summarize_judge() -> None:
    df = pd.DataFrame(
        [
            {"slice": "single_doc", "correctness": 5, "faithfulness": 1, "error": None},
            {"slice": "single_doc", "correctness": 2, "faithfulness": 0, "error": None},
            {"slice": "rewrite", "correctness": 4, "faithfulness": 1, "error": None},
        ]
    )

    summary = summarize_judge(df)

    assert summary["overall"] == {
        "correctness": 3.667,
        "share_4_plus": 0.667,
        "flagged": 1,
        "judged": 3,
        "errors": 0,
    }
    assert summary["by_slice"] == {
        "single_doc": {"correctness": 3.5, "share_4_plus": 0.5, "items": 2},
        "rewrite": {"correctness": 4.0, "share_4_plus": 1.0, "items": 1},
    }


@pytest.mark.unit
def test_summarize_judge_leaves_errors_out_of_the_scores() -> None:
    df = pd.DataFrame(
        [
            {"slice": "single_doc", "correctness": 4, "faithfulness": 1, "error": None},
            {"slice": "single_doc", "error": "boom"},
        ]
    )

    summary = summarize_judge(df)

    assert summary["overall"] == {"correctness": 4.0, "share_4_plus": 1.0, "flagged": 0, "judged": 1, "errors": 1}
    assert summary["by_slice"]["single_doc"]["items"] == 1


@pytest.mark.unit
def test_judge_items_faithfulness_comes_from_the_claims(judge_items: JudgeItems) -> None:
    df = judge_items(
        [make_case("q001"), make_case("q002")],
        faithful=[faithfulness(True, True), faithfulness(True, False)],
        correct=[correctness(5), correctness(3)],
    )

    assert df["faithfulness"].tolist() == [1, 0]
    assert df["unsupported"].tolist() == [[], ["claim 1"]]
    assert df["correctness"].tolist() == [5, 3]
    assert df["error"].isna().all()


@pytest.mark.unit
def test_judge_items_judges_only_answered(judge_items: JudgeItems) -> None:
    df = judge_items(
        [make_case("q001", decision="refused"), make_case("q002", decision="error"), make_case("q003")],
        faithful=[faithfulness(True)],
        correct=[correctness(5)],
    )

    assert df["id"].tolist() == ["q003"]


@pytest.mark.unit
def test_judge_items_continues_after_an_error(judge_items: JudgeItems) -> None:
    df = judge_items(
        [make_case("q001"), make_case("q002")],
        faithful=[RuntimeError("boom"), faithfulness(True)],
        correct=[correctness(4)],
    )

    assert df["id"].tolist() == ["q001", "q002"]
    assert "boom" in df["error"][0]
    assert df["correctness"][1] == 4


@pytest.mark.unit
def test_judge_items_wrong_context_is_an_error(judge_items: JudgeItems) -> None:
    df = judge_items([make_case("q001", found_doc_ids=["RB-02", "RB-99"])], faithful=[], correct=[])

    assert "Incorrect context for q001" in df["error"][0]


@pytest.mark.unit
def test_judge_items_does_not_repeat_blocked_searches(judge_items: JudgeItems, search: Mock) -> None:
    judge_items(
        [make_case("q001", queries=["executed", "blocked"], searches=1)],
        faithful=[faithfulness(True)],
        correct=[correctness(4)],
    )

    search.invoke.assert_called_once_with("executed")


@pytest.mark.unit
def test_run_judge_saves_all_files(judged_run: AsyncMock, golden_set_path: str, tmp_path: Path) -> None:
    asyncio.run(run_judge(golden_set_path, RUN_NAME))

    (run_dir,) = (tmp_path / "judge_runs").iterdir()
    config = json.loads((run_dir / "config.json").read_text())
    summary = json.loads((run_dir / "summary.json").read_text())
    results = pd.read_csv(tmp_path / "judge_results.csv")

    assert (run_dir / "items.jsonl").exists()
    assert config["agent_run_name"] == RUN_NAME
    assert config["judge_model"] == "judge-model"
    assert config["item_count"] == 1
    assert summary["overall"]["correctness"] == 4.0
    assert results["agent_run_name"].tolist() == [RUN_NAME]
    assert results["correctness"].tolist() == [4.0]


@pytest.mark.unit
def test_run_judge_keeps_answers_if_the_summary_fails(
    judged_run: AsyncMock, golden_set_path: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(f"{RUN_EVALS}.summarize_judge", Mock(side_effect=RuntimeError("summary failed")))

    with pytest.raises(RuntimeError, match="summary failed"):
        asyncio.run(run_judge(golden_set_path, RUN_NAME))

    assert len(list((tmp_path / "judge_runs").glob("*/items.jsonl"))) == 1


@pytest.mark.unit
def test_run_judge_all_answers_failed(judged_run: AsyncMock, golden_set_path: str, tmp_path: Path) -> None:
    judged_run.return_value = pd.DataFrame([{"id": "q001", "slice": "single_doc", "error": "boom"}])

    with pytest.raises(RuntimeError, match="failed on every answer"):
        asyncio.run(run_judge(golden_set_path, RUN_NAME))

    assert len(list((tmp_path / "judge_runs").glob("*/items.jsonl"))) == 1
    assert not (tmp_path / "judge_results.csv").exists()


@pytest.mark.unit
def test_cli_judge_needs_run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    judge = AsyncMock()
    monkeypatch.setattr(f"{RUN_EVALS}.run_judge", judge)
    monkeypatch.setattr(sys, "argv", ["sre-eval", "--judge"])

    with pytest.raises(SystemExit):
        main()

    assert "--judge needs --run" in capsys.readouterr().err
    judge.assert_not_called()


@pytest.mark.unit
def test_cli_judge_uses_the_given_run(monkeypatch: pytest.MonkeyPatch) -> None:
    judge = AsyncMock()
    monkeypatch.setattr(f"{RUN_EVALS}.run_judge", judge)
    monkeypatch.setattr(sys, "argv", ["sre-eval", "--judge", "--run", RUN_NAME])

    main()

    judge.assert_awaited_once_with("./runbook-copilot/evals/golden_set.jsonl", RUN_NAME)

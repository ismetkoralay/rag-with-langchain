from math import isnan, nan

import pandas as pd
import pytest

from sre_assistant.evals.metrics import hit_at_k, precision_at_k, recall_at_k, reciprocal_rank, refusal_metrics


@pytest.mark.unit
@pytest.mark.parametrize(
    ("retrieved", "expected", "k", "result"),
    [
        pytest.param(["res-1"], {}, 5, nan, id="return nan for no expected"),
        pytest.param(["res-1"], {"exp-1"}, 5, 0.0, id="return 0 for no hit at k=5"),
        pytest.param(
            ["res-1", "res-2", "res-3", "res-4", "res-5"], {"exp-1", "exp-2"}, 3, 0.0, id="return 0 for no hit at k=3"
        ),
        pytest.param(["res-1", "res-2"], {"res-1"}, 5, 1.0, id="return 1 for hit at first at k=5"),
        pytest.param(["res-1", "res-2"], {"res-2"}, 3, 1.0, id="return 1 for hit at first at k=3"),
    ],
)
def test_hit_at_k(retrieved: list[str], expected: set[str], k: int, result: float) -> None:
    hit = hit_at_k(retrieved, expected, k)
    if isnan(result):
        assert isnan(hit)
    else:
        assert hit == result


@pytest.mark.unit
@pytest.mark.parametrize(
    ("retrieved", "expected", "k", "result"),
    [
        pytest.param(["res-1"], {}, 5, nan, id="return nan for no expected"),
        pytest.param(["res-1"], {"exp-1"}, 5, 0.0, id="return 0 when expected not found at k=5"),
        pytest.param(
            ["res-1", "res-2", "res-3", "res-4", "res-5"],
            {
                "res-1",
            },
            3,
            1.0,
            id="return 1 when single expected found at k=3",
        ),
        pytest.param(
            ["res-1", "res-2", "rest-3", "res-4", "res-5"],
            {"res-1", "res-6"},
            5,
            0.5,
            id="return 0.5 when one of the two expected found at k=5",
        ),
        pytest.param(
            ["res-1", "res-2", "rest-3", "res-4", "res-5"],
            {"res-1", "res-6", "res-7"},
            5,
            0.333,
            id="return 0.333 when one of the three expected found at k=5",
        ),
        pytest.param(
            ["res-1", "res-2", "rest-3", "res-4", "res-5"],
            {"res-1", "res-2", "res-7"},
            5,
            0.667,
            id="return 0.667 when two of the three expected found at k=5",
        ),
        pytest.param(
            ["res-1", "res-2", "rest-3", "res-4", "res-5"],
            {"res-1", "res-2"},
            5,
            1.0,
            id="return 1 when two of the two expected found at k=5",
        ),
    ],
)
def test_recall_at_k(retrieved: list[str], expected: set[str], k: int, result: float) -> None:
    recall = recall_at_k(retrieved, expected, k)
    if isnan(result):
        assert isnan(recall)
    else:
        assert recall == result


@pytest.mark.unit
@pytest.mark.parametrize(
    ("retrieved", "expected", "k", "result"),
    [
        pytest.param(["res-1"], set(), 5, nan, id="return 0 for no expected"),
        pytest.param(["res-1"], {"exp-1"}, 5, 0.0, id="return 0 when no expected found at k=5"),
        pytest.param(
            ["res-1", "res-2", "res-3"],
            {"res-1", "res-2", "res-3"},
            3,
            1.0,
            id="return 1 when we found only what we expected at k=3",
        ),
        pytest.param(
            ["res-1", "res-2"], {"res-1"}, 2, 0.5, id="return 0.5 when half of the returned is what we expected at k=2"
        ),
        pytest.param(
            ["res-1", "res-2", "res-3"],
            {"res-1"},
            3,
            0.333,
            id="return 0.333 when 1/3 of the returned is what we expected at k=3",
        ),
    ],
)
def test_precision_at_k(retrieved: list[str], expected: set[str], k: int, result: float) -> None:
    precision = precision_at_k(retrieved, expected, k)
    if isnan(result):
        assert isnan(precision)
    else:
        assert precision == result


@pytest.mark.unit
@pytest.mark.parametrize(
    ("retrieved", "expected", "result"),
    [
        pytest.param(["res-1"], {}, nan, id="return 0 for no expected"),
        pytest.param(["res-1"], {"res-2"}, 0.0, id="return 0 when expected not found in retrieved"),
        pytest.param(["res-1", "res-2"], {"res-1"}, 1, id="return 1 when first retrieved is one of the expected"),
        pytest.param(["res-1", "res-2"], {"res-2"}, 0.5, id="return 0.5 when second retrieved is one of the expected"),
        pytest.param(
            ["res-1", "res-2", "res-3"], {"res-3"}, 0.333, id="return 0.333 when third retrieved is one of the expected"
        ),
    ],
)
def test_reciprocal_rank_at_k(retrieved: list[str], expected: set[str], result: float) -> None:
    mrr = reciprocal_rank(retrieved, expected)
    if isnan(result):
        assert isnan(mrr)
    else:
        assert mrr == result


@pytest.mark.unit
@pytest.mark.parametrize(
    ("refused", "should_refuse", "result"),
    [
        pytest.param(
            pd.Series([False, False]),
            pd.Series([True, False]),
            {"refuse_precision": 0.0, "refuse_recall": 0.0, "refuse_f1": 0.0},
            id="Returns 0 when there is nothing to refuse",
        ),
        pytest.param(
            pd.Series([False, True, True, True, True, False, True, True, True, True, True, False, True]),
            pd.Series([True, False, True, True, False, True, True, True, True, True, True, False, True]),
            {"refuse_precision": 0.8, "refuse_recall": 0.8, "refuse_f1": 0.8},
            id="80 percent correct refusal",
        ),
    ],
)
def test_refusal_metrics(refused: pd.Series[bool], should_refuse: pd.Series[bool], result: dict[str, float]) -> None:
    m = refusal_metrics(refused, should_refuse)
    assert m == result

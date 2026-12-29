from math import nan

from pandas import Series


def hit_at_k(retrieved: list[str], expected: set[str], k: int) -> float:
    """ "Return 1 if we find at least one right document in the top k"""
    if not expected:
        return nan
    return float(any(d in expected for d in retrieved[:k]))


def recall_at_k(retrieved: list[str], expected: set[str], k: int) -> float:
    """ "Return what fraction of the right documents we find"""
    if not expected:
        return nan
    return round(len(expected & set(retrieved[:k])) / len(expected), 3)


def precision_at_k(retrieved: list[str], expected: set[str], k: int) -> float:
    """Return what fraction of what we returned is right"""
    if not expected:
        return nan
    top = retrieved[:k]
    return round(len(expected & set(top)) / len(top) if top else 0.0, 3)


def reciprocal_rank(retrieved: list[str], expected: set[str]) -> float:
    """Return how high was the first right document"""
    if not expected:
        return nan
    for rank, d in enumerate(retrieved, start=1):
        if d in expected:
            return round(1 / rank, 3)
    return 0.0


def refusal_metrics(refused: Series[bool], should_refuse: Series[bool]) -> dict[str, float]:
    """Return refuse precision, recall and F1. Positive means refused."""
    correct_refusals = (refused & should_refuse).sum()

    refusal_precision = 0.0 if refused.sum() == 0 else correct_refusals / refused.sum()
    refusal_recall = 0.0 if should_refuse.sum() == 0 else correct_refusals / should_refuse.sum()

    refusal_f1 = (
        0.0
        if (refusal_precision + refusal_recall) == 0
        else 2 * refusal_precision * refusal_recall / (refusal_precision + refusal_recall)
    )

    return {
        "refuse_precision": round(refusal_precision, 3),
        "refuse_recall": round(refusal_recall, 3),
        "refuse_f1": round(refusal_f1, 3),
    }

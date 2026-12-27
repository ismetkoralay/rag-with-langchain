from typing import cast

import pytest
from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore

from sre_assistant.retrieval.store import search

Result = tuple[Document, float]


class MockVectorStore:
    def __init__(self, results: list[Result]) -> None:
        self.results = results
        self.requested_k: int | None = None

    def similarity_search_with_score(self, query: str, k: int) -> list[Result]:
        self.requested_k = k
        return self.results[:k]


def make_result(doc_id: str, chunk_index: int, score: float) -> Result:
    return Document(page_content="text", metadata={"doc_id": doc_id, "chunk_index": chunk_index}), score


def run_search(store: MockVectorStore, k: int, fetch_k: int = 20) -> list[tuple[str, int]]:
    results = search(cast(QdrantVectorStore, store), "any question", k, fetch_k)
    return [(doc.metadata["doc_id"], doc.metadata["chunk_index"]) for doc, _ in results]


@pytest.mark.unit
def test_search_returns_same_order_for_ties() -> None:
    top = make_result("RB-30", 0, 0.5)
    a = make_result("RB-01", 2, 0.25)
    b = make_result("RB-26", 0, 0.25)
    c = make_result("RB-01", 1, 0.25)

    expected = [("RB-30", 0), ("RB-01", 1), ("RB-01", 2)]
    assert run_search(MockVectorStore([top, a, b, c]), k=3) == expected
    assert run_search(MockVectorStore([b, c, a, top]), k=3) == expected


@pytest.mark.unit
def test_search_fetches_more_than_it_returns() -> None:
    store = MockVectorStore([make_result("RB-01", i, 1.0 - i / 10) for i in range(8)])

    assert len(run_search(store, k=3, fetch_k=6)) == 3
    assert store.requested_k == 6

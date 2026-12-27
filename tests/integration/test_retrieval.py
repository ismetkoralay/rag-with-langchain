import json

import pytest
from langchain_qdrant import RetrievalMode

from sre_assistant.config import REPO_ROOT
from sre_assistant.retrieval.store import get_vector_store, search

CASES = [
    json.loads(line)
    for line in (REPO_ROOT / "tests/fixtures/retrieval_cases.jsonl").read_text().splitlines()
    if line.strip()
]


@pytest.mark.integration
@pytest.mark.parametrize("case", CASES, ids=lambda c: c["query"][:40])
def test_expected_doc_in_top_3(test_collection: str, case: dict[str, str]) -> None:
    store = get_vector_store(test_collection, RetrievalMode.HYBRID)
    results = search(store, case["query"], k=3)
    assert case["expected_doc_id"] in [doc.metadata["doc_id"] for doc, _ in results]

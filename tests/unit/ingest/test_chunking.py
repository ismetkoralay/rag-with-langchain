from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from sre_assistant.ingest.chunking import form_chunk_id, header_recursive, semantic


class FakeEmbeddings(Embeddings):
    """Two dimensions: how much a text is about databases, and how much about coffee."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return [float(text.count("database")), float(text.count("coffee"))]


empty_doc = Document(page_content="")


@pytest.mark.unit
def test_header_recursive_with_empty_doc() -> None:
    result = header_recursive(empty_doc)
    assert result is not None
    assert len(result) == 0


@pytest.mark.unit
def test_semantic_with_empty_doc() -> None:
    result = semantic(empty_doc, FakeEmbeddings())
    assert result is not None
    assert len(result) == 0


short_doc = Document(
    page_content="---\ndoc_id: doc-1\ntitle: doc title\n---\ntest content",
    metadata={
        "doc_id": "doc-1",
        "title": "doc title",
        "type": "runbook",
        "services": ["test"],
        "team": "test-team",
        "source": "test.md",
    },
)


@pytest.mark.unit
def test_header_recursive_with_short_doc() -> None:
    result = header_recursive(short_doc)
    assert result is not None
    assert len(result) == 1
    assert result[0].metadata["doc_id"] == "doc-1"
    assert result[0].metadata["title"] == "doc title"
    assert result[0].metadata["type"] == "runbook"
    assert result[0].metadata["services"] == ["test"]
    assert result[0].metadata["team"] == "test-team"
    assert result[0].metadata["source"] == "test.md"
    assert result[0].metadata["chunk_index"] == 0
    assert result[0].metadata["ingest"] == {
        "chunker": "header_recursive",
        "chunk_size": 800,
        "chunk_overlap": 100,
        "embedding_model": "embedding-model",
    }
    assert result[0].page_content == "doc title\n\n\n---\ndoc_id: doc-1\ntitle: doc title\n---\ntest content"


@pytest.mark.unit
def test_semantic_with_short_doc() -> None:
    result = semantic(short_doc, FakeEmbeddings())
    assert result is not None
    assert len(result) == 1
    assert result[0].metadata["doc_id"] == "doc-1"
    assert result[0].metadata["title"] == "doc title"
    assert result[0].metadata["type"] == "runbook"
    assert result[0].metadata["services"] == ["test"]
    assert result[0].metadata["team"] == "test-team"
    assert result[0].metadata["source"] == "test.md"
    assert result[0].metadata["chunk_index"] == 0
    assert result[0].metadata["ingest"] == {
        "chunker": "semantic",
        "breakpoint_type": "percentile",
        "breakpoint_amount": 95,
        "min_chunk_size": 200,
        "embedding_model": "embedding-model",
    }
    assert result[0].page_content == "doc title\n\n\n---\ndoc_id: doc-1\ntitle: doc title\n---\ntest content"


long_doc = Document(
    page_content="---\ndoc_id: doc-1\ntitle: doc title\n---\ntest content" + "\ntest content" * 100,
    metadata={
        "doc_id": "doc-1",
        "title": "doc title",
        "type": "runbook",
        "services": ["test"],
        "team": "test-team",
        "source": "test.md",
    },
)


@pytest.mark.unit
def test_header_recursive_with_long_doc() -> None:
    result = header_recursive(long_doc)
    assert result is not None
    assert len(result) == 2
    for i, res in enumerate(result):
        assert res.metadata["doc_id"] == "doc-1"
        assert res.metadata["title"] == "doc title"
        assert res.metadata["type"] == "runbook"
        assert res.metadata["services"] == ["test"]
        assert res.metadata["team"] == "test-team"
        assert res.metadata["source"] == "test.md"
        assert res.metadata["chunk_index"] == i
        assert res.metadata["ingest"] == {
            "chunker": "header_recursive",
            "chunk_size": 800,
            "chunk_overlap": 100,
            "embedding_model": "embedding-model",
        }
        assert "\ntest content" in res.page_content
        if i == 0:
            assert "doc title\n\n\n---\ndoc_id: doc-1\ntitle: doc title\n---" in res.page_content


@pytest.mark.unit
def test_semantic_with_long_doc() -> None:
    result = semantic(long_doc, FakeEmbeddings())
    assert result is not None
    assert len(result) == 1
    for i, res in enumerate(result):
        assert res.metadata["doc_id"] == "doc-1"
        assert res.metadata["title"] == "doc title"
        assert res.metadata["type"] == "runbook"
        assert res.metadata["services"] == ["test"]
        assert res.metadata["team"] == "test-team"
        assert res.metadata["source"] == "test.md"
        assert res.metadata["chunk_index"] == i
        assert res.metadata["ingest"] == {
            "chunker": "semantic",
            "breakpoint_type": "percentile",
            "breakpoint_amount": 95,
            "min_chunk_size": 200,
            "embedding_model": "embedding-model",
        }
        assert "\ntest content" in res.page_content
        if i == 0:
            assert "doc title\n\n\n---\ndoc_id: doc-1\ntitle: doc title\n---" in res.page_content


doc_with_headers_page_content = (
    "---\ndoc_id: doc-1\ntitle: doc title\ntype: test\nservices: [test-service]\nteam: test\n---\n"
    + "# Title Here\n"
    + "## Section One\n"
    + "Some content for section one\n\n"
    + "Some more content here\n\n"
    + "## Section Two\n"
    + "A little content for section two"
)
doc_with_headers = Document(
    page_content=doc_with_headers_page_content,
    metadata={
        "doc_id": "doc-1",
        "title": "doc title",
        "type": "runbook",
        "services": ["test"],
        "team": "test-team",
        "source": "test.md",
    },
)


@pytest.mark.unit
def test_header_recursive_with_doc_with_headers() -> None:
    result = header_recursive(doc_with_headers)
    assert result is not None
    assert len(result) == 3
    for i, res in enumerate(result):
        assert res.metadata["doc_id"] == "doc-1"
        assert res.metadata["title"] == "doc title"
        assert res.metadata["type"] == "runbook"
        assert res.metadata["services"] == ["test"]
        assert res.metadata["team"] == "test-team"
        assert res.metadata["source"] == "test.md"
        assert res.metadata["chunk_index"] == i
        assert res.metadata["ingest"] == {
            "chunker": "header_recursive",
            "chunk_size": 800,
            "chunk_overlap": 100,
            "embedding_model": "embedding-model",
        }

    assert (
        result[0].page_content
        == "doc title\n\n\n---\ndoc_id: doc-1\ntitle: doc title\ntype: test\nservices: [test-service]\nteam: test\n---"
    )
    assert (
        result[1].page_content
        == "doc title\nTitle Here > Section One\n\nSome content for section one  \nSome more content here"
    )
    assert result[1].metadata["h1"] == "Title Here"
    assert result[1].metadata["h2"] == "Section One"
    assert result[2].page_content == "doc title\nTitle Here > Section Two\n\nA little content for section two"
    assert result[2].metadata["h1"] == "Title Here"
    assert result[2].metadata["h2"] == "Section Two"


@pytest.mark.unit
def test_semantic_with_doc_with_headers() -> None:
    result = semantic(doc_with_headers, FakeEmbeddings())
    assert result is not None
    assert len(result) == 3
    for i, res in enumerate(result):
        assert res.metadata["doc_id"] == "doc-1"
        assert res.metadata["title"] == "doc title"
        assert res.metadata["type"] == "runbook"
        assert res.metadata["services"] == ["test"]
        assert res.metadata["team"] == "test-team"
        assert res.metadata["source"] == "test.md"
        assert res.metadata["chunk_index"] == i
        assert res.metadata["ingest"] == {
            "chunker": "semantic",
            "breakpoint_type": "percentile",
            "breakpoint_amount": 95,
            "min_chunk_size": 200,
            "embedding_model": "embedding-model",
        }

    assert (
        result[0].page_content
        == "doc title\n\n\n---\ndoc_id: doc-1\ntitle: doc title\ntype: test\nservices: [test-service]\nteam: test\n---"
    )
    assert (
        result[1].page_content
        == "doc title\nTitle Here > Section One\n\nSome content for section one  \nSome more content here"
    )
    assert result[1].metadata["h1"] == "Title Here"
    assert result[1].metadata["h2"] == "Section One"
    assert result[2].page_content == "doc title\nTitle Here > Section Two\n\nA little content for section two"
    assert result[2].metadata["h1"] == "Title Here"
    assert result[2].metadata["h2"] == "Section Two"


doc_with_separator_page_content = (
    "---\ndoc_id: doc-1\ntitle: doc title\ntype: test\nservices: [test-service]\nteam: test\n---\n"
    + "# Title Here\n"
    + "## Section One\n"
    + "Some content for section one.\n\n"
    + "Some more content here!\n\n"
    + "Another content\n\n"
)
doc_with_separator = Document(
    page_content=doc_with_separator_page_content,
    metadata={
        "doc_id": "doc-1",
        "title": "doc title",
        "type": "runbook",
        "services": ["test"],
        "team": "test-team",
        "source": "test.md",
    },
)


@pytest.mark.unit
def test_semantic_with_doc_with_separator() -> None:
    result = semantic(doc_with_separator, FakeEmbeddings())
    assert result is not None
    assert len(result) == 2
    for i, res in enumerate(result):
        assert res.metadata["doc_id"] == "doc-1"
        assert res.metadata["title"] == "doc title"
        assert res.metadata["type"] == "runbook"
        assert res.metadata["services"] == ["test"]
        assert res.metadata["team"] == "test-team"
        assert res.metadata["source"] == "test.md"
        assert res.metadata["chunk_index"] == i
        assert res.metadata["ingest"] == {
            "chunker": "semantic",
            "breakpoint_type": "percentile",
            "breakpoint_amount": 95,
            "min_chunk_size": 200,
            "embedding_model": "embedding-model",
        }

    assert (
        result[0].page_content
        == "doc title\n\n\n---\ndoc_id: doc-1\ntitle: doc title\ntype: test\nservices: [test-service]\nteam: test\n---"
    )
    assert (
        result[1].page_content
        == "doc title\nTitle Here > Section One\n\nSome content"
        + " for section one. Some more content here! Another content"
    )
    assert result[1].metadata["h1"] == "Title Here"
    assert result[1].metadata["h2"] == "Section One"


DB = "The database is slow and connections are waiting in the pool. "
COFFEE = "The coffee machine on the second floor needs new beans today. "


@pytest.mark.unit
def test_semantic_splits_when_topic_changes() -> None:
    doc = Document(
        page_content="# Title\n\n## Diagnosis\n" + DB * 5 + COFFEE * 5,
        metadata={"doc_id": "doc-1", "title": "doc title"},
    )
    result = semantic(doc, FakeEmbeddings())

    assert len(result) == 2
    assert "database" in result[0].page_content
    assert "coffee" not in result[0].page_content
    assert "coffee" in result[1].page_content


@pytest.mark.unit
def test_form_chunk_id() -> None:
    chunk = Document(
        page_content="test",
        metadata={
            "doc_id": "doc-1",
            "chunk_index": 15,
        },
    )
    result = form_chunk_id(chunk)
    parsed_uuid = UUID(result)

    assert result is not None
    assert parsed_uuid.version == 5
    assert result == str(uuid5(NAMESPACE_URL, "doc-1:15"))

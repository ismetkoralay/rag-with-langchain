from functools import lru_cache

from langchain_core.documents import Document
from langchain_core.tools import tool
from langchain_qdrant import QdrantVectorStore, RetrievalMode

from sre_assistant.config import settings

from .store import get_vector_store, search


@lru_cache
def _store() -> QdrantVectorStore:
    return get_vector_store(settings.kb_collection_name, RetrievalMode.HYBRID)


@tool(parse_docstring=True, response_format="content_and_artifact")
def search_runbooks(query: str) -> tuple[str, list[Document]]:
    """Search Brightcart's SRE runbooks and incident postmortems.

    Covers alerts, diagnosis and mitigation steps, rollbacks, kill switches,
    database migrations, the incident process and past incidents.
    Use specific terms: alert names, error codes, service names or symptoms.

    Args:
        query: The term to search in vector store.
    """

    results = search(_store(), query, settings.top_k, settings.fetch_k)
    docs = [doc for doc, _ in results]
    text = "\n\n".join(f"[{d.metadata['doc_id']}] {d.page_content}" for d in docs)
    return text, docs

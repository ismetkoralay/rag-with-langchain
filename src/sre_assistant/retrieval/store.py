from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore, RetrievalMode

from sre_assistant.config import settings
from sre_assistant.llm import get_embeddings, get_sparse_embeddings


def get_vector_store(collection: str, retrieval_mode: RetrievalMode = RetrievalMode.DENSE) -> QdrantVectorStore:
    """Returns qdrant vector store from the existing collection"""
    return QdrantVectorStore.from_existing_collection(
        collection_name=collection,
        embedding=get_embeddings(),
        sparse_embedding=get_sparse_embeddings(),
        retrieval_mode=retrieval_mode,
        url=settings.vector_store_url,
        api_key=settings.vector_store_api_key.get_secret_value(),
        prefer_grpc=True,
        grpc_port=settings.vector_store_grpc_port,
    )


def search(store: QdrantVectorStore, query: str, k: int, fetch_k: int = 20) -> list[tuple[Document, float]]:
    """Returns similarity search results from qdrant vector store with score"""
    results = store.similarity_search_with_score(query, k=fetch_k)
    results.sort(key=lambda r: (-round(r[1], 6), r[0].metadata["doc_id"], r[0].metadata["chunk_index"]))
    return results[:k]

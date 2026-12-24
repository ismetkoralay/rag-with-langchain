from langchain_qdrant import QdrantVectorStore, RetrievalMode

from sre_assistant.config import settings
from sre_assistant.llm import get_embeddings, get_sparse_embeddings


def get_vector_store(collection: str, retrieval_mode: RetrievalMode = RetrievalMode.DENSE) -> QdrantVectorStore:
    return QdrantVectorStore.from_existing_collection(
        collection_name=collection,
        embedding=get_embeddings(),
        sparse_embedding=get_sparse_embeddings(),
        retrieval_mode=retrieval_mode,
        url=settings.vector_store_url,
        api_key=settings.vector_store_api_key.get_secret_value(),
        prefer_grpc=True,
    )

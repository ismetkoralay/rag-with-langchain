from langchain_openai import OpenAIEmbeddings
from langchain_qdrant import FastEmbedSparse

from .config import settings


def get_sparse_embeddings() -> FastEmbedSparse:
    return FastEmbedSparse(model_name="Qdrant/bm25")


def get_embeddings() -> OpenAIEmbeddings:
    return OpenAIEmbeddings(
        base_url=settings.llm_base_url,
        model=settings.embedding_model,
        api_key=settings.llm_api_key,
        check_embedding_ctx_length=False,
    )

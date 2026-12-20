from langchain_openai import OpenAIEmbeddings

from .config import settings


def get_embeddings() -> OpenAIEmbeddings:
    return OpenAIEmbeddings(
        base_url=settings.llm_base_url,
        model=settings.embedding_model,
        api_key=settings.llm_api_key,
        check_embedding_ctx_length=False,
    )

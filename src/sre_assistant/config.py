"""Settings read from the environment and `.env`, so no other module has to."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: SecretStr = SecretStr("api-key")

    chat_model: str = "qwen3.5:9b"
    judge_model: str = "gemma4:12b"

    vector_store_url: str = "http://localhost:6333"
    vector_store_grpc_port: int = 6334
    vector_store_api_key: SecretStr = SecretStr("api-key")

    kb_collection_name: str = "knowledge_base"
    kb_test_collection_name: str = "test_knowledge_base"

    kb_semantic_collection_name: str = "knowledge_base_semantic"
    kb_test_semantic_collection_name: str = "test_knowledge_base_semantic"

    embedding_model: str = "nomic-embed-text:v1.5"
    top_k: int = 5
    top_k_test: int = 3
    fetch_k: int = 20

    chunk_size: int = 800
    overlap_chunk_size: int = 100

    knowledge_base_dir: Path = REPO_ROOT / "knowledge_base"

    tracing: Literal["none", "phoenix", "langfuse", "both"] = "none"
    phoenix_endpoint: str = "http://localhost:6006/v1/traces"
    phoenix_api_key: SecretStr = SecretStr("api-key")

    langfuse_public_key: SecretStr = SecretStr("langfuse-public-key")
    langfuse_secret_key: SecretStr = SecretStr("langfuse-secret-key")
    langfuse_base_url: str = "https://cloud.langfuse.com"


settings = Settings()

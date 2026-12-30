from pathlib import Path

import pytest
from pydantic import SecretStr

from sre_assistant.config import Settings, settings


@pytest.mark.unit
def test_llm_base_url_loaded_from_env() -> None:
    assert settings.llm_base_url == "http://llm-url/v1"


@pytest.mark.unit
def test_llm_api_key_loaded_from_env() -> None:
    assert settings.llm_api_key == SecretStr("llm-key")


@pytest.mark.unit
def test_chat_model_loaded_from_env() -> None:
    assert settings.chat_model == "chat-model"


@pytest.mark.unit
def test_judge_model_loaded_from_env() -> None:
    assert settings.judge_model == "judge-model"


@pytest.mark.unit
def test_vector_store_url_loaded_from_env() -> None:
    assert settings.vector_store_url == "http://vector-url"


@pytest.mark.unit
def test_vector_store_grpc_port_loaded_from_env() -> None:
    assert settings.vector_store_grpc_port == 1234


@pytest.mark.unit
def test_vector_store_api_key_loaded_from_env() -> None:
    assert settings.vector_store_api_key == SecretStr("vector-key")


@pytest.mark.unit
def test_kb_collection_name_loaded_from_env() -> None:
    assert settings.kb_collection_name == "collection-name"


@pytest.mark.unit
def test_kb_test_collection_name_loaded_from_env() -> None:
    assert settings.kb_test_collection_name == "test-collection-name"


@pytest.mark.unit
def test_kb_semantic_collection_name_loaded_from_env() -> None:
    assert settings.kb_semantic_collection_name == "semantic-collection-name"


@pytest.mark.unit
def test_kb_test_semantic_collection_name_loaded_from_env() -> None:
    assert settings.kb_test_semantic_collection_name == "test-semantic-collection-name"


@pytest.mark.unit
def test_embedding_model_loaded_from_env() -> None:
    assert settings.embedding_model == "embedding-model"


@pytest.mark.unit
def test_top_k_loaded_from_env() -> None:
    assert settings.top_k == 3


@pytest.mark.unit
def test_top_k_test_loaded_from_env() -> None:
    assert settings.top_k_test == 2


@pytest.mark.unit
def test_fetch_k_loaded_from_env() -> None:
    assert settings.fetch_k == 10


@pytest.mark.unit
def test_chunk_size_loaded_from_env() -> None:
    assert settings.chunk_size == 800


@pytest.mark.unit
def test_overlap_chunk_size_loaded_from_env() -> None:
    assert settings.overlap_chunk_size == 100


@pytest.mark.unit
def test_knowledge_base_dir_loaded_from_env() -> None:
    assert settings.knowledge_base_dir == Path("knowledge-base-path")


@pytest.mark.unit
def test_default_settings_isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own `.env` and shell variables out of these tests."""
    NAMES = (
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "CHAT_MODEL",
        "JUDGE_MODEL",
        "VECTOR_STORE_URL",
        "VECTOR_STORE_GRPC_PORT",
        "VECTOR_STORE_API_KEY",
        "KB_COLLECTION_NAME",
        "KB_TEST_COLLECTION_NAME",
        "KB_SEMANTIC_COLLECTION_NAME",
        "KB_TEST_SEMANTIC_COLLECTION_NAME",
        "EMBEDDING_MODEL",
        "TOP_K",
        "TOP_K_TEST",
        "FETCH_K",
        "CHUNK_SIZE",
        "OVERLAP_CHUNK_SIZE",
        "KNOWLEDGE_BASE_DIR",
    )
    monkeypatch.chdir(tmp_path)
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)

    default_settings = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]

    assert default_settings.llm_base_url == "http://localhost:11434/v1"
    assert default_settings.llm_api_key == SecretStr("api-key")
    assert default_settings.chat_model == "qwen3.5:9b"
    assert default_settings.judge_model == "gemma4:12b"
    assert default_settings.vector_store_url == "http://localhost:6333"
    assert default_settings.vector_store_grpc_port == 6334
    assert default_settings.vector_store_api_key == SecretStr("api-key")
    assert default_settings.kb_collection_name == "knowledge_base"
    assert default_settings.kb_test_collection_name == "test_knowledge_base"
    assert default_settings.kb_semantic_collection_name == "knowledge_base_semantic"
    assert default_settings.kb_test_semantic_collection_name == "test_knowledge_base_semantic"
    assert default_settings.embedding_model == "nomic-embed-text:v1.5"
    assert default_settings.top_k == 5
    assert default_settings.top_k_test == 3
    assert default_settings.fetch_k == 20
    assert default_settings.chunk_size == 800
    REPO_ROOT = Path(__file__).resolve().parents[2]
    assert default_settings.knowledge_base_dir == Path(REPO_ROOT / "knowledge_base")

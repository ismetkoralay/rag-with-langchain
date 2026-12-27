import os
from collections.abc import Iterator

import pytest
from pydantic import SecretStr
from testcontainers.community.qdrant import QdrantContainer

from sre_assistant.config import REPO_ROOT, settings
from sre_assistant.ingest.index import ingest
from sre_assistant.retrieval.tools import _store


@pytest.fixture(scope="session")
def test_collection() -> Iterator[str]:
    with (
        QdrantContainer("qdrant/qdrant:v1.16.3", api_key="test") as qdrant,
        pytest.MonkeyPatch().context() as mp,
    ):
        host = qdrant.get_container_host_ip()
        mp.setattr(settings, "vector_store_url", f"http://{host}:{qdrant.get_exposed_port(6333)}")
        mp.setattr(settings, "vector_store_grpc_port", int(qdrant.get_exposed_port(6334)))
        mp.setattr(settings, "vector_store_api_key", SecretStr("test"))
        # .env.test has fake values for these
        mp.setattr(settings, "llm_base_url", os.getenv("TEST_LLM_BASE_URL", "http://localhost:11434/v1"))
        mp.setattr(settings, "embedding_model", "nomic-embed-text:v1.5")
        mp.setattr(settings, "kb_collection_name", "kb_test")
        _store.cache_clear()
        ingest(REPO_ROOT / "tests/fixtures/kb", "kb_test")
        yield "kb_test"

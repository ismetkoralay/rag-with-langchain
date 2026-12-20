import argparse
from pathlib import Path

from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore, RetrievalMode

from sre_assistant.config import settings
from sre_assistant.llm import get_embeddings

from .chunking import CHUNKERS, form_chunk_id
from .loader import load_doc


def build_store(
    chunks: list[Document],
    chunk_ids: list[str],
    embeddings: OpenAIEmbeddings,
    vector_store_url: str,
    api_key: str,
    collection_name: str,
    retrieval_mode: RetrievalMode,
    recreate: bool,
) -> QdrantVectorStore:
    return QdrantVectorStore.from_documents(
        chunks,
        embeddings,
        ids=chunk_ids,
        url=vector_store_url,
        prefer_grpc=True,
        api_key=api_key,
        force_recreate=recreate,
        collection_name=collection_name,
        retrieval_mode=retrieval_mode,
    )


def ingest(
    source_dir: Path,
    collection: str,
    chunker: str = "header_recursive",
    retrieval_mode: RetrievalMode = RetrievalMode.DENSE,
    recreate: bool = True,
) -> int:
    """Load, chunk, embed and upsert every .md under source_dir. Returns the chunk count."""
    docs = [load_doc(p) for p in sorted(source_dir.rglob("*.md"))]
    chunks = [c for d in docs for c in CHUNKERS[chunker](d)]
    chunk_ids = [form_chunk_id(c) for c in chunks]
    build_store(
        chunks,
        chunk_ids,
        get_embeddings(),
        settings.vector_store_url,
        settings.vector_store_api_key.get_secret_value(),
        collection,
        retrieval_mode,
        recreate,
    )
    return len(chunks)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest knowledge base docs into Qdrant")
    parser.add_argument("--source", type=Path, default=settings.knowledge_base_dir)
    parser.add_argument("--collection", default=settings.kb_collection_name)
    parser.add_argument("--chunker", choices=list(CHUNKERS), default="header_recursive")
    parser.add_argument("--retrieval-mode", choices=set(RetrievalMode), default="dense")
    parser.add_argument("--no-recreate", action="store_true")
    args = parser.parse_args()
    n = ingest(args.source, args.collection, args.chunker, args.retrieval_mode, recreate=not args.no_recreate)
    print(f"Ingested {n} chunks into {args.collection}")

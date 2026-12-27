from uuid import NAMESPACE_URL, uuid5

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_experimental.text_splitter import SemanticChunker
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from sre_assistant.config import settings
from sre_assistant.llm import get_embeddings

markdown_header_splitter = MarkdownHeaderTextSplitter(headers_to_split_on=[("#", "h1"), ("##", "h2")])


def organize_chunks(doc: Document, splits: list[Document]) -> list[Document]:
    chunks: list[Document] = []
    for i, chunk in enumerate(splits):
        path = " > ".join(v for k, v in chunk.metadata.items() if k in ("h1", "h2") and v != doc.metadata["title"])
        chunks.append(
            Document(
                page_content=f"{doc.metadata['title']}\n{path}\n\n{chunk.page_content}",
                metadata={**doc.metadata, **chunk.metadata, "chunk_index": i},
            )
        )
    return chunks


def header_recursive(
    doc: Document,
) -> list[Document]:
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size, chunk_overlap=settings.overlap_chunk_size
    )

    md_header_splits = markdown_header_splitter.split_text(doc.page_content)
    text_splits = text_splitter.split_documents(md_header_splits)

    chunks = organize_chunks(doc, text_splits)

    for c in chunks:
        c.metadata["ingest"] = {
            "chunker": "header_recursive",
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.overlap_chunk_size,
            "embedding_model": settings.embedding_model,
        }

    return chunks


def semantic(
    doc: Document,
    embeddings: Embeddings | None = None,
) -> list[Document]:
    if embeddings is None:
        embeddings = get_embeddings()

    text_splitter = SemanticChunker(
        embeddings=embeddings,
        breakpoint_threshold_type="percentile",
        breakpoint_threshold_amount=95,
        min_chunk_size=200,
    )

    md_header_splits = markdown_header_splitter.split_text(doc.page_content)
    text_splits = text_splitter.split_documents(md_header_splits)

    chunks = organize_chunks(doc, text_splits)

    for c in chunks:
        c.metadata["ingest"] = {
            "chunker": "semantic",
            "breakpoint_type": "percentile",
            "breakpoint_amount": 95,
            "min_chunk_size": 200,
            "embedding_model": settings.embedding_model,
        }

    return chunks


def form_chunk_id(chunk: Document) -> str:
    return str(uuid5(NAMESPACE_URL, f"{chunk.metadata['doc_id']}:{chunk.metadata['chunk_index']}"))


CHUNKERS = {"header_recursive": header_recursive, "semantic": semantic}

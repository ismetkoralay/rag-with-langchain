from langchain_core.documents import Document


def dedupe_doc_ids(chunks: list[Document]) -> list[str]:
    """Ranked doc_ids, first occurrence wins."""
    seen, out = set(), []
    for c in chunks:
        d = c.metadata["doc_id"]
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out

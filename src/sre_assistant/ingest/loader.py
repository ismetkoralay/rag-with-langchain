from pathlib import Path

import yaml
from langchain_core.documents import Document


def load_doc(path: Path) -> Document:
    text = path.read_text(encoding="utf-8")
    _, fm, body = text.split("---\n", 2)
    meta = yaml.safe_load(fm)
    meta["source"] = path.as_posix()
    return Document(page_content=body.strip(), metadata=meta)

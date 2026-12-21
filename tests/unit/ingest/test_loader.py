from pathlib import Path

import pytest

from sre_assistant.ingest.loader import load_doc

CURRENT_PATH = Path(__file__).resolve().parents[0]


@pytest.mark.unit
def test_load_doc_throws_with_nonexistin_doc() -> None:
    with pytest.raises(FileNotFoundError):
        load_doc(Path(f"{CURRENT_PATH}/non_existing.md"))


@pytest.mark.unit
def test_load_doc_throws_with_invalid_yaml_header_doc() -> None:
    with pytest.raises(ValueError, match="not enough values to unpack"):
        load_doc(Path(f"{CURRENT_PATH}/invalid_yaml_header.md"))


@pytest.mark.unit
def test_load_doc_successful_with_existin_doc() -> None:
    result = load_doc(Path(f"{CURRENT_PATH}/test_kb.md"))
    assert result is not None
    assert result.page_content == "# Unit Test Doc\n\n## Overview\nDummy content"
    assert result.metadata["doc_id"] == "TEST-1"
    assert result.metadata["title"] == "Unit Test Doc"
    assert result.metadata["type"] == "Test"
    assert result.metadata["services"] == ["test"]
    assert result.metadata["team"] == "test"
    assert result.metadata["source"].split("/")[-1] == "test_kb.md"

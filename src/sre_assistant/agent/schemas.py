from typing import Literal

from pydantic import BaseModel, Field


class RunbookAnswer(BaseModel):
    """The final answer to an on-call question."""

    decision: Literal["answered", "refused"] = Field(
        description="'refused' if the search results don't answer the question"
    )
    answer: str = Field(description="The answer, or a short reason for refusing")
    citations: list[str] = Field(description="doc_ids that support the answer, e.g. ['RB-04']. Empty if refused")

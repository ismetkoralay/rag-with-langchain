from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints


class AskRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class AskResponse(BaseModel):
    request_id: str = Field(description="The unique identifier of the chat")
    decision: Literal["answered", "refused"] = Field(description="Shows whether the question is answered or refused")
    answer: str = Field(description="The answer from the assistant")
    citations: list[str] = Field(description="Citated document ids if there is any")
    searches: list[str] = Field(description="The list of the queries made to the knowledge base")
    latency_ms: int = Field(description="The time it takes for the assistant")

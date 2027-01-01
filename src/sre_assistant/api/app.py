import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.sse import EventSourceResponse, ServerSentEvent

from sre_assistant.agent.agent import answer_question, build_agent, stream_answer
from sre_assistant.llm import get_chat_model
from sre_assistant.observability.tracing import setup_tracing

from .request_log import RequestLog, track_request
from .schemas import AskRequest, AskResponse

logger = logging.getLogger("sre_assistant.api")


def setup_logging() -> None:
    logger.setLevel(logging.INFO)
    if not logger.handlers:  # don't add it twice
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    callbacks = setup_tracing()
    agent = build_agent(get_chat_model())

    app.state.callbacks = callbacks
    app.state.agent = agent

    setup_logging()

    yield


app = FastAPI(lifespan=lifespan)


@app.get("/healthz")
def health() -> dict[str, str]:
    return {"message": "API is running"}


@app.post("/ask")
async def ask(request: AskRequest) -> AskResponse:
    req = RequestLog("/ask")
    try:
        with track_request(req):
            answer, queries, _, searches = await answer_question(app.state.agent, request.question, app.state.callbacks)
            req.decision = answer.decision
            req.searches = searches
            return AskResponse(
                decision=answer.decision,
                answer=answer.answer,
                citations=answer.citations,
                latency_ms=req.latency_ms,
                request_id=req.request_id,
                searches=queries,
            )
    except Exception as e:
        raise HTTPException(503, f"The assistant is unavailable. Request id: {req.request_id}") from e


@app.post("/ask/stream", response_class=EventSourceResponse)
async def ask_stream(request: AskRequest) -> AsyncGenerator[ServerSentEvent]:
    req = RequestLog("/ask/stream")
    try:
        with track_request(req):
            async for event in stream_answer(app.state.agent, request.question, app.state.callbacks):
                data = event.data
                if event.type == "results":
                    req.searches += 1
                elif event.type == "final":
                    req.decision = event.data["decision"]
                    data["request_id"] = req.request_id
                    data["latency_ms"] = req.latency_ms

                yield ServerSentEvent(data=data, event=event.type)
    except Exception:  # noqa: BLE001
        message = f"The assistant is unavailable. Request id: {req.request_id}"
        yield ServerSentEvent(event="error", data={"detail": message})

import json
import logging
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from uuid import uuid4

logger = logging.getLogger("sre_assistant.api")


@dataclass
class RequestLog:
    path: str
    request_id: str = field(default_factory=lambda: str(uuid4()))
    start: float = field(default_factory=lambda: time.perf_counter())
    status: int = 200
    decision: str | None = None
    error: str | None = None
    searches: int = 0

    @property
    def latency_ms(self) -> int:
        elapsed_seconds = time.perf_counter() - self.start
        return round(elapsed_seconds * 1000)


@contextmanager
def track_request(req: RequestLog) -> Generator[None]:
    try:
        yield
    except Exception as e:
        req.status = 503
        req.error = repr(e)
        raise
    finally:
        level = logging.ERROR if req.error else logging.INFO
        logger.log(
            level,
            json.dumps(
                {
                    "level": logging.getLevelName(level),
                    "request_id": req.request_id,
                    "path": req.path,
                    "status": req.status,
                    "decision": req.decision,
                    "searches": req.searches,
                    "latency_ms": req.latency_ms,
                    "error": req.error,
                }
            ),
        )

from langchain_core.callbacks import BaseCallbackHandler
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from opentelemetry.sdk.trace import TracerProvider
from phoenix.otel import register

from sre_assistant.config import settings


def setup_tracing() -> list[BaseCallbackHandler]:
    callbacks: list[BaseCallbackHandler] = []
    if settings.tracing in ("phoenix", "both"):
        register(
            project_name="brightcart",
            endpoint=settings.phoenix_endpoint,
            auto_instrument=True,
            api_key=settings.phoenix_api_key.get_secret_value(),
            batch=True,
            set_global_tracer_provider=False,
        )

    if settings.tracing in ("langfuse", "both"):
        public_key = settings.langfuse_public_key.get_secret_value()
        Langfuse(
            public_key=public_key,
            secret_key=settings.langfuse_secret_key.get_secret_value(),
            base_url=settings.langfuse_base_url,
            tracer_provider=TracerProvider(),  # its own provider, or it replaces Phoenix's sender
        )
        callbacks.append(CallbackHandler(public_key=public_key))

    return callbacks

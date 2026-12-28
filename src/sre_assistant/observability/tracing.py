from phoenix.otel import register

from sre_assistant.config import settings


def setup_tracing() -> None:
    if settings.tracing == "phoenix":
        register(
            project_name="brightcart",
            endpoint=settings.phoenix_endpoint,
            auto_instrument=True,
            api_key=settings.phoenix_api_key.get_secret_value(),
            batch=True,
        )

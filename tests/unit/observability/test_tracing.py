from unittest.mock import Mock

import pytest

from sre_assistant.config import settings
from sre_assistant.observability.tracing import setup_tracing


@pytest.fixture
def register(monkeypatch: pytest.MonkeyPatch) -> Mock:
    mock = Mock()
    monkeypatch.setattr("sre_assistant.observability.tracing.register", mock)
    return mock


@pytest.mark.unit
def test_tracing_off(register: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tracing", "none")
    callbacks = setup_tracing()
    register.assert_not_called()
    assert callbacks == []


@pytest.mark.unit
def test_tracing_phoenix(register: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tracing", "phoenix")
    setup_tracing()
    register.assert_called_once()
    assert register.call_args.kwargs["endpoint"] == settings.phoenix_endpoint
    assert register.call_args.kwargs["batch"] is True
    assert register.call_args.kwargs["set_global_tracer_provider"] is False


@pytest.mark.unit
def test_tracing_langfuse(register: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    client, handler = Mock(), Mock()
    monkeypatch.setattr("sre_assistant.observability.tracing.Langfuse", client)
    monkeypatch.setattr("sre_assistant.observability.tracing.CallbackHandler", handler)
    monkeypatch.setattr(settings, "tracing", "langfuse")

    assert setup_tracing() == [handler.return_value]
    assert client.call_args.kwargs["base_url"] == settings.langfuse_base_url
    register.assert_not_called()
    assert "tracer_provider" in client.call_args.kwargs

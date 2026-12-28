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
    setup_tracing()
    register.assert_not_called()


@pytest.mark.unit
def test_tracing_phoenix(register: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tracing", "phoenix")
    setup_tracing()
    register.assert_called_once()
    assert register.call_args.kwargs["endpoint"] == settings.phoenix_endpoint
    assert register.call_args.kwargs["batch"] is True

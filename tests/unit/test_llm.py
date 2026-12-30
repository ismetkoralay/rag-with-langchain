import pytest

from sre_assistant.config import settings
from sre_assistant.llm import get_judge_model


@pytest.mark.unit
def test_get_judge_model_return_with_correct_config() -> None:
    judge_model = get_judge_model()
    assert judge_model.model == settings.judge_model
    assert judge_model.reasoning_effort == "none"
    assert judge_model.temperature == 0
    assert judge_model.max_tokens == 3000

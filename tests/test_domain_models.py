from app.domain.models import Provider, ProviderOptions, ReasoningEffort, VerifiedJobInput
from uuid import uuid4
from pydantic import ValidationError
import pytest

def test_provider_options_defaults():
    options = ProviderOptions(
        provider=Provider.GPT,
        model="gpt-6.1-sol",
    )

    assert options.reasoning_effort == ReasoningEffort.MEDIUM
    assert options.web_search is False

def test_valid_job_input():
    job = VerifiedJobInput(
        job_id=uuid4(),
        question="  Python이란 무엇인가요?  ",
        context="",
        options=ProviderOptions(
            provider=Provider.GPT,
            model="gpt-6.1-sol",
        ),
        timeout_seconds=90,
    )

    assert job.question == "  Python이란 무엇인가요?  "
    assert job.timeout_seconds == 90


@pytest.mark.parametrize("question", ["", "   ", "가" * 2731])
def test_invalid_question(question):
    with pytest.raises(ValidationError):
        VerifiedJobInput(
            job_id=uuid4(),
            question=question,
            context="",
            options=ProviderOptions(
                provider=Provider.GPT,
                model="gpt-6.1-sol",
            ),
            timeout_seconds=90,
        )
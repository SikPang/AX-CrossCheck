from uuid import uuid4

import pytest

from app.application.orchestrator import Orchestrator
from app.domain.enums import Provider, ProviderErrorCode
from app.domain.models import ProviderOptions, VerifiedJobInput
from app.providers.mock import MockProvider


def make_job(provider: Provider, timeout_seconds: float = 90) -> VerifiedJobInput:
    models = {
        Provider.GPT: "gpt-6.1-sol",
        Provider.CLAUDE: "claude-sonnet-5-5",
    }

    return VerifiedJobInput(
        job_id=uuid4(),
        question="Test question",
        context="",
        options=ProviderOptions(provider=provider, model=models[provider]),
        timeout_seconds=timeout_seconds,
    )

@pytest.mark.asyncio
async def test_provider_selection():
    orchestrator = Orchestrator({
        Provider.GPT: MockProvider(),
        Provider.CLAUDE: MockProvider(
            error_code=ProviderErrorCode.USAGE_LIMIT
        ),
    })

    gpt_result = await orchestrator.execute(make_job(Provider.GPT))
    claude_result = await orchestrator.execute(make_job(Provider.CLAUDE))

    assert gpt_result.outcome == "b_complete"
    assert claude_result.outcome == ProviderErrorCode.USAGE_LIMIT

@pytest.mark.asyncio
async def test_orchestrator_timeout():
    orchestrator = Orchestrator({
        Provider.GPT: MockProvider(delay_seconds=60),
    })

    result = await orchestrator.execute(
        make_job(Provider.GPT, timeout_seconds=0.01)
    )

    assert result.outcome == ProviderErrorCode.TIMEOUT
    assert result.answer is None
from uuid import uuid4

import pytest

from app.domain.enums import Provider, ProviderErrorCode
from app.domain.models import ProviderOptions, VerifiedJobInput
from app.providers.mock import MockProvider


def make_job() -> VerifiedJobInput:
    return VerifiedJobInput(
        job_id=uuid4(),
        question="Test question",
        context="",
        options=ProviderOptions(
            provider=Provider.GPT,
            model="gpt-6.1-sol",
        ),
        timeout_seconds=90,
    )


@pytest.mark.asyncio
async def test_mock_success():
    provider = MockProvider()
    result = await provider.execute(make_job())

    assert result.outcome == "b_complete"
    assert result.answer == "Mock response"
    assert result.error_code is None


@pytest.mark.asyncio
async def test_mock_failure():
    provider = MockProvider(error_code=ProviderErrorCode.USAGE_LIMIT)
    result = await provider.execute(make_job())

    assert result.outcome == ProviderErrorCode.USAGE_LIMIT
    assert result.answer is None
    assert result.error_code == ProviderErrorCode.USAGE_LIMIT
import asyncio
from uuid import uuid4

import pytest

from app.application.ports import ProviderPort
from app.domain.enums import Provider, ProviderErrorCode, ReasoningEffort
from app.domain.models import ProviderOptions, VerifiedJobInput
from app.providers.mock import MockProvider

pytestmark = pytest.mark.asyncio(loop_scope="function")


def make_job(timeout_seconds: float = 90) -> VerifiedJobInput:
    return VerifiedJobInput(
        job_id=uuid4(),
        question="Test question",
        context="",
        options=ProviderOptions(
            provider=Provider.CLAUDE,
            model="claude-sonnet-5-5",
            reasoning_effort=ReasoningEffort.HIGH,
            web_search=True,
        ),
        timeout_seconds=timeout_seconds,
    )


async def test_mock_success() -> None:
    provider: ProviderPort = MockProvider()
    job = make_job()

    result = await provider.execute(job)

    assert result.outcome == "b_complete"
    assert result.answer == "Mock response"
    assert result.error_code is None
    assert result.requested_model == job.options.model
    assert result.requested_effort is job.options.reasoning_effort
    assert result.reported_model is None
    assert result.reported_effort is None
    assert result.token_usage is None
    assert result.evidence.search_performed is None
    assert result.evidence.page_fetch_performed is None
    assert result.duration_seconds >= 0


@pytest.mark.parametrize(
    "code",
    [
        ProviderErrorCode.USAGE_LIMIT,
        ProviderErrorCode.TIMEOUT,
        ProviderErrorCode.AUTHENTICATION_FAILED,
    ],
)
async def test_mock_failure(code: ProviderErrorCode) -> None:
    provider: ProviderPort = MockProvider(error_code=code)
    job = make_job()

    result = await provider.execute(job)

    assert result.outcome is code
    assert result.answer is None
    assert result.error_code is code
    assert result.requested_model == job.options.model
    assert result.requested_effort is job.options.reasoning_effort
    assert result.reported_model is None
    assert result.reported_effort is None
    assert result.token_usage is None


async def test_delayed_mock_allows_caller_to_enforce_timeout() -> None:
    job = make_job(timeout_seconds=0.01)
    provider: ProviderPort = MockProvider(delay_seconds=60)

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(job.timeout_seconds):
            await provider.execute(job)


async def test_delayed_mock_propagates_cancellation() -> None:
    provider: ProviderPort = MockProvider(delay_seconds=60)
    task = asyncio.create_task(provider.execute(make_job()))
    await asyncio.sleep(0)

    assert task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

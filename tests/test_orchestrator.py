import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.application import orchestrator as orchestrator_module
from app.application.orchestrator import Orchestrator
from app.application.ports import ProviderPort
from app.domain.enums import Provider, ProviderErrorCode, ReasoningEffort
from app.domain.models import (
    ProviderOptions,
    ProviderResult,
    TokenUsage,
    VerifiedJobInput,
    WebEvidence,
    WebSource,
    WebToolEvent,
)
from app.providers.mock import MockProvider

pytestmark = pytest.mark.asyncio(loop_scope="function")


def make_job(
    provider: Provider = Provider.GPT,
    *,
    timeout_seconds: float = 90,
    web_search: bool = False,
) -> VerifiedJobInput:
    models = {
        Provider.GPT: "gpt-6.1-sol",
        Provider.CLAUDE: "claude-sonnet-5-5",
    }

    return VerifiedJobInput(
        job_id=uuid4(),
        question="  참조 질문\r\ncafe\u0301  ",
        context="",
        options=ProviderOptions(
            provider=provider,
            model=models[provider],
            reasoning_effort=ReasoningEffort.HIGH,
            web_search=web_search,
        ),
        timeout_seconds=timeout_seconds,
    )


def make_result(job: VerifiedJobInput, **overrides: object) -> ProviderResult:
    return ProviderResult.model_validate(
        {
            "outcome": "b_complete",
            "answer": "Synthetic answer",
            "requested_model": job.options.model,
            "requested_effort": job.options.reasoning_effort,
            "duration_seconds": 0.5,
            **overrides,
        }
    )


def assert_failure(
    result: ProviderResult, job: VerifiedJobInput, code: ProviderErrorCode
) -> None:
    assert result.outcome is code
    assert result.error_code is code
    assert result.answer is None
    assert result.requested_model == job.options.model
    assert result.requested_effort is job.options.reasoning_effort
    assert result.duration_seconds >= 0


class WaitingProvider:
    def __init__(self, *, suppress_cancellation: bool = False) -> None:
        self.started = asyncio.Event()
        self.cleaned_up = asyncio.Event()
        self.suppress_cancellation = suppress_cancellation

    async def execute(self, job: VerifiedJobInput) -> ProviderResult:
        self.started.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            if self.suppress_cancellation:
                return make_result(job)
            raise
        finally:
            self.cleaned_up.set()
        raise AssertionError("Waiting provider completed without cancellation")


@pytest.mark.parametrize("selected", list(Provider))
async def test_provider_selection_awaits_only_registered_adapter(
    selected: Provider,
) -> None:
    adapters = {
        provider: MagicMock(spec=ProviderPort, wraps=MockProvider())
        for provider in Provider
    }
    job = make_job(selected)

    result = await Orchestrator(adapters).execute(job)

    assert result.outcome == "b_complete"
    assert result.requested_model == job.options.model
    for provider, adapter in adapters.items():
        if provider is selected:
            adapter.execute.assert_awaited_once_with(job)
            assert adapter.execute.await_args.args[0] is job
        else:
            adapter.execute.assert_not_called()


async def test_unregistered_provider_fails_without_fallback() -> None:
    adapter = AsyncMock(spec=ProviderPort)
    job = make_job(Provider.CLAUDE)

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.MODEL_CALL_FAILED)
    assert result.reported_model is None
    assert result.reported_effort is None
    assert result.token_usage is None
    assert result.evidence == WebEvidence()
    adapter.execute.assert_not_called()


async def test_orchestrator_enforces_budget_and_provider_cleans_up() -> None:
    adapter = WaitingProvider()
    job = make_job(timeout_seconds=0.01)
    orchestrator = Orchestrator({Provider.GPT: adapter})

    result = await asyncio.wait_for(orchestrator.execute(job), timeout=1)

    assert_failure(result, job, ProviderErrorCode.TIMEOUT)
    assert adapter.started.is_set()
    assert adapter.cleaned_up.is_set()


async def test_external_cancellation_reaches_provider_and_propagates() -> None:
    adapter = WaitingProvider()
    orchestrator = Orchestrator({Provider.GPT: adapter})

    async with asyncio.TaskGroup() as group:
        task = group.create_task(orchestrator.execute(make_job()))
        await asyncio.wait_for(adapter.started.wait(), timeout=1)
        assert task.cancel()

    assert adapter.cleaned_up.is_set()
    with pytest.raises(asyncio.CancelledError):
        task.result()


async def test_result_returned_after_budget_expires_cannot_succeed() -> None:
    adapter = WaitingProvider(suppress_cancellation=True)
    job = make_job(timeout_seconds=0.01)
    orchestrator = Orchestrator({Provider.GPT: adapter})

    result = await asyncio.wait_for(orchestrator.execute(job), timeout=1)

    assert_failure(result, job, ProviderErrorCode.TIMEOUT)
    assert adapter.cleaned_up.is_set()


async def test_adapter_cannot_turn_external_cancellation_into_success() -> None:
    adapter = WaitingProvider(suppress_cancellation=True)
    orchestrator = Orchestrator({Provider.GPT: adapter})

    async with asyncio.TaskGroup() as group:
        task = group.create_task(orchestrator.execute(make_job()))
        await asyncio.wait_for(adapter.started.wait(), timeout=1)
        assert task.cancel()

    assert adapter.cleaned_up.is_set()
    with pytest.raises(asyncio.CancelledError):
        task.result()


async def test_done_task_observed_after_deadline_cannot_succeed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = 0.0
    monkeypatch.setattr(orchestrator_module, "perf_counter", lambda: clock)

    async def finish_late(job: VerifiedJobInput) -> ProviderResult:
        nonlocal clock
        clock = 2.0
        return make_result(job)

    job = make_job(timeout_seconds=1)
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.side_effect = finish_late

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.TIMEOUT)


async def test_repeated_cancellation_waits_for_in_progress_provider_cleanup() -> None:
    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()
    cleanup_finished = asyncio.Event()
    observed_task: asyncio.Task | None = None

    async def execute_with_cleanup(job: VerifiedJobInput) -> ProviderResult:
        nonlocal observed_task
        observed_task = asyncio.current_task()
        try:
            await asyncio.Future()
        finally:
            cleanup_started.set()
            await release_cleanup.wait()
            cleanup_finished.set()
        raise AssertionError("Provider must be cancelled before completing")

    job = make_job(timeout_seconds=0.01)
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.side_effect = execute_with_cleanup
    orchestrator = Orchestrator({Provider.GPT: adapter})

    async with asyncio.TaskGroup() as group:
        task = group.create_task(orchestrator.execute(job))
        try:
            await asyncio.wait_for(cleanup_started.wait(), timeout=1)
            assert observed_task is not task
            for _ in range(2):
                assert task.cancel()
                await asyncio.sleep(0)
                assert not task.done()
        finally:
            release_cleanup.set()

    assert cleanup_finished.is_set()
    with pytest.raises(asyncio.CancelledError):
        task.result()


@pytest.mark.parametrize(
    ("exception", "code"),
    [
        (RuntimeError, ProviderErrorCode.MODEL_CALL_FAILED),
        (TimeoutError, ProviderErrorCode.TIMEOUT),
    ],
)
async def test_adapter_exception_maps_to_failure(
    exception: type[Exception], code: ProviderErrorCode
) -> None:
    job = make_job()
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.side_effect = exception("Synthetic adapter error")

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, code)
    assert result.reported_model is None
    assert result.reported_effort is None
    assert result.token_usage is None
    adapter.execute.assert_awaited_once_with(job)


@pytest.mark.parametrize(
    "invalid", [None, {"outcome": "b_complete"}, "Synthetic answer"]
)
async def test_wrong_result_type_is_an_incomplete_response(invalid: object) -> None:
    job = make_job()
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = invalid

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.INCOMPLETE_RESPONSE)


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("requested_model", "unexpected-model", ProviderErrorCode.MODEL_MISMATCH),
        ("reported_model", "unexpected-model", ProviderErrorCode.MODEL_MISMATCH),
        (
            "requested_effort",
            ReasoningEffort.LOW,
            ProviderErrorCode.REASONING_EFFORT_MISMATCH,
        ),
        ("reported_effort", "low", ProviderErrorCode.REASONING_EFFORT_MISMATCH),
    ],
)
async def test_model_and_effort_mismatches_reject_success_and_keep_observations(
    field: str, value: str, code: ProviderErrorCode
) -> None:
    job = make_job(web_search=True)
    evidence = WebEvidence(
        search_performed=True,
        tool_events=(WebToolEvent(tool_name="web_search", status="completed"),),
        sources=(WebSource(url="https://example.test"),),
    )
    usage = TokenUsage(output_tokens=12)
    metadata = {
        "reported_model": job.options.model,
        "reported_effort": job.options.reasoning_effort.value,
        "evidence": evidence,
        "token_usage": usage,
    }
    observed = make_result(job, **{**metadata, field: value})
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = observed

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, code)
    assert result.contract_error is (code if field.startswith("requested_") else None)
    assert result.reported_model == observed.reported_model
    assert result.reported_effort == observed.reported_effort
    assert result.evidence == evidence
    assert result.token_usage == usage
    assert result.duration_seconds == observed.duration_seconds


@pytest.mark.parametrize(
    "reported", [False, True], ids=["unreported", "matching-reports"]
)
async def test_missing_model_and_effort_reports_are_distinct_from_mismatch(
    reported: bool,
) -> None:
    job = make_job()
    observed = make_result(
        job,
        reported_model=job.options.model if reported else None,
        reported_effort=job.options.reasoning_effort.value if reported else None,
    )
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = observed

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert result == observed


@pytest.mark.parametrize(
    "evidence",
    [
        pytest.param(WebEvidence(search_performed=True), id="reported-search"),
        pytest.param(WebEvidence(page_fetch_performed=True), id="reported-fetch"),
        pytest.param(
            WebEvidence(
                tool_events=(WebToolEvent(tool_name="web_search", status="failed"),)
            ),
            id="search-attempt",
        ),
        pytest.param(
            WebEvidence(
                tool_events=(WebToolEvent(tool_name="web_fetch", status="completed"),)
            ),
            id="fetch-attempt",
        ),
    ],
)
async def test_disabled_web_search_rejects_web_activity(evidence: WebEvidence) -> None:
    job = make_job(web_search=False)
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = make_result(job, evidence=evidence)

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.WEB_SEARCH_FAILED)


@pytest.mark.parametrize(
    ("tool_name", "flag"),
    [("web_search", "search_performed"), ("web_fetch", "page_fetch_performed")],
)
@pytest.mark.parametrize(
    "performed", [False, True, None], ids=["contradiction", "consistent", "unreported"]
)
async def test_completed_web_event_checks_explicit_evidence_flag(
    tool_name: str, flag: str, performed: bool | None
) -> None:
    job = make_job(web_search=True)
    observed = make_result(
        job,
        evidence={
            flag: performed,
            "tool_events": [
                {
                    "tool_name": tool_name,
                    "status": "completed",
                    "target_url": "https://example.test",
                }
            ],
            "sources": [{"title": "Unlinked source"}, {"url": "https://example.test"}],
        },
    )
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = observed

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    if performed is False:
        assert_failure(result, job, ProviderErrorCode.WEB_SEARCH_FAILED)
    else:
        assert result == observed


async def test_explicitly_failed_web_search_without_evidence_cannot_succeed() -> None:
    job = make_job(web_search=True)
    evidence = WebEvidence(
        search_performed=False,
        tool_events=(WebToolEvent(tool_name="web_search", status="failed"),),
    )
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = make_result(job, evidence=evidence)

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.WEB_SEARCH_FAILED)


async def test_enabled_web_search_requires_tool_records_even_with_a_source() -> None:
    job = make_job(web_search=True)
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = make_result(
        job,
        evidence=WebEvidence(
            search_performed=True, sources=(WebSource(url="https://example.test"),)
        ),
    )

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.WEB_SEARCH_FAILED)


@pytest.mark.parametrize("status", ["failed", "in_progress"])
async def test_completed_web_tool_does_not_make_other_unfinished_tools_valid(
    status: str,
) -> None:
    job = make_job(web_search=True)
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = make_result(
        job,
        evidence=WebEvidence(
            search_performed=True,
            tool_events=(
                WebToolEvent(tool_name="web_search", status="completed"),
                WebToolEvent(tool_name="web_fetch", status=status),
            ),
            sources=(WebSource(url="https://example.test"),),
        ),
    )

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.WEB_SEARCH_FAILED)


@pytest.mark.parametrize(
    "sources",
    [
        pytest.param((), id="missing"),
        pytest.param((WebSource(title="Title only"),), id="title-only"),
        pytest.param((WebSource(url="   "),), id="blank-url"),
        pytest.param((WebSource(url="https://"),), id="missing-host"),
        pytest.param((WebSource(url="ftp://example.test"),), id="non-http-url"),
        pytest.param(
            (WebSource(url="https://user@example.test"),), id="embedded-userinfo"
        ),
        pytest.param((WebSource(url="https://[invalid"),), id="malformed-url"),
    ],
)
async def test_completed_web_tool_requires_an_identifiable_source(
    sources: tuple[WebSource, ...],
) -> None:
    job = make_job(web_search=True)
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = make_result(
        job,
        evidence=WebEvidence(
            tool_events=(WebToolEvent(tool_name="web_search", status="completed"),),
            sources=sources,
        ),
    )

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.WEB_SEARCH_FAILED)


async def test_provider_failure_keeps_its_error_and_metadata() -> None:
    job = make_job(web_search=True)
    observed = make_result(
        job,
        outcome=ProviderErrorCode.USAGE_LIMIT,
        error_code=ProviderErrorCode.USAGE_LIMIT,
        answer=None,
        reported_model="observed-fallback-model",
        reported_effort=ReasoningEffort.LOW.value,
        token_usage=TokenUsage(input_tokens=15),
        evidence=WebEvidence(search_performed=False),
    )
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = observed

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.USAGE_LIMIT)
    assert result == observed


@pytest.mark.parametrize(
    ("requested", "contract_error"),
    [
        ({"requested_model": "unexpected-model"}, ProviderErrorCode.MODEL_MISMATCH),
        (
            {"requested_effort": ReasoningEffort.LOW},
            ProviderErrorCode.REASONING_EFFORT_MISMATCH,
        ),
    ],
)
async def test_provider_failure_keeps_primary_error_when_request_metadata_conflicts(
    requested: dict[str, object],
    contract_error: ProviderErrorCode,
) -> None:
    job = make_job(web_search=True)
    observed = make_result(
        job,
        outcome=ProviderErrorCode.USAGE_LIMIT,
        error_code=ProviderErrorCode.USAGE_LIMIT,
        answer=None,
        reported_model="observed-fallback-model",
        reported_effort=ReasoningEffort.LOW.value,
        token_usage=TokenUsage(input_tokens=15),
        evidence=WebEvidence(search_performed=False),
        **requested,
    )
    adapter = AsyncMock(spec=ProviderPort)
    adapter.execute.return_value = observed

    result = await Orchestrator({Provider.GPT: adapter}).execute(job)

    assert_failure(result, job, ProviderErrorCode.USAGE_LIMIT)
    assert result.contract_error is contract_error
    assert result.reported_model == observed.reported_model
    assert result.reported_effort == observed.reported_effort
    assert result.token_usage == observed.token_usage
    assert result.evidence == observed.evidence
    assert result.duration_seconds == observed.duration_seconds

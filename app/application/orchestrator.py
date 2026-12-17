import asyncio
from time import perf_counter
from urllib.parse import urlsplit

from app.application.ports import ProviderPort
from app.domain.enums import Provider, ProviderErrorCode
from app.domain.models import ProviderResult, VerifiedJobInput, WebEvidence


class Orchestrator:
    def __init__(self, providers: dict[Provider, ProviderPort]):
        self._providers = dict(providers)

    async def execute(self, job: VerifiedJobInput) -> ProviderResult:
        started = perf_counter()
        provider = self._providers.get(job.options.provider)

        if provider is None:
            return self._failure(job, ProviderErrorCode.MODEL_CALL_FAILED, started)

        deadline = started + job.timeout_seconds
        task = asyncio.create_task(provider.execute(job))
        try:
            _, pending = await asyncio.wait(
                {task}, timeout=max(0, deadline - perf_counter())
            )
        except asyncio.CancelledError:
            await self._cancel_provider(task)
            raise

        if pending or perf_counter() >= deadline:
            await self._cancel_provider(task)
            return self._failure(job, ProviderErrorCode.TIMEOUT, started)

        try:
            result = task.result()
        except TimeoutError:
            return self._failure(job, ProviderErrorCode.TIMEOUT, started)
        # The adapter boundary maps unexpected errors to structured failures.
        except Exception:  # noqa: BLE001
            return self._failure(job, ProviderErrorCode.MODEL_CALL_FAILED, started)

        if not isinstance(result, ProviderResult):
            return self._failure(job, ProviderErrorCode.INCOMPLETE_RESPONSE, started)

        contract_error = self._request_contract_error(job, result)
        if contract_error is not None:
            return self._failure(
                job,
                result.error_code or contract_error,
                started,
                result,
                contract_error=contract_error,
            )

        if result.error_code is None:
            error = self._validate_success(job, result)
            if error is not None:
                return self._failure(job, error, started, result)

        return result

    @staticmethod
    async def _cancel_provider(task: asyncio.Task[ProviderResult]) -> None:
        task.cancel()
        interrupted: asyncio.CancelledError | None = None
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError as error:
                # Keep waiting so repeated caller cancellation cannot interrupt cleanup.
                interrupted = error

        if not task.cancelled():
            task.exception()
        if interrupted is not None:
            raise interrupted

    @staticmethod
    def _failure(
        job: VerifiedJobInput,
        code: ProviderErrorCode,
        started: float,
        result: ProviderResult | None = None,
        *,
        contract_error: ProviderErrorCode | None = None,
    ) -> ProviderResult:
        return ProviderResult(
            outcome=code,
            error_code=code,
            contract_error=contract_error,
            requested_model=job.options.model,
            requested_effort=job.options.reasoning_effort,
            reported_model=result.reported_model if result is not None else None,
            reported_effort=result.reported_effort if result is not None else None,
            token_usage=result.token_usage if result is not None else None,
            evidence=result.evidence if result is not None else WebEvidence(),
            duration_seconds=result.duration_seconds
            if result is not None
            else perf_counter() - started,
        )

    @staticmethod
    def _request_contract_error(
        job: VerifiedJobInput, result: ProviderResult
    ) -> ProviderErrorCode | None:
        if result.requested_model != job.options.model:
            return ProviderErrorCode.MODEL_MISMATCH

        if result.requested_effort != job.options.reasoning_effort:
            return ProviderErrorCode.REASONING_EFFORT_MISMATCH

        return None

    @staticmethod
    def _validate_success(
        job: VerifiedJobInput, result: ProviderResult
    ) -> ProviderErrorCode | None:
        if (
            result.reported_model is not None
            and result.reported_model != job.options.model
        ):
            return ProviderErrorCode.MODEL_MISMATCH

        if (
            result.reported_effort is not None
            and result.reported_effort != job.options.reasoning_effort.value
        ):
            return ProviderErrorCode.REASONING_EFFORT_MISMATCH

        if not Orchestrator._valid_web_evidence(
            job.options.web_search, result.evidence
        ):
            return ProviderErrorCode.WEB_SEARCH_FAILED

        return None

    @staticmethod
    def _valid_web_evidence(enabled: bool, evidence: WebEvidence) -> bool:
        if not enabled:
            return not (
                evidence.search_performed
                or evidence.page_fetch_performed
                or evidence.tool_events
            )

        if not any(
            event.tool_name in {"web_search", "web_fetch", "find_in_page"}
            for event in evidence.tool_events
        ):
            return False

        for event in evidence.tool_events:
            if event.status != "completed":
                return False
            if event.tool_name == "web_search" and evidence.search_performed is False:
                return False
            if (
                event.tool_name == "web_fetch"
                and evidence.page_fetch_performed is False
            ):
                return False

        return any(
            Orchestrator._identifiable_url(source.url) for source in evidence.sources
        )

    @staticmethod
    def _identifiable_url(url: str | None) -> bool:
        if (
            not url
            or len(url) > 4096
            or any(char.isspace() or ord(char) < 32 for char in url)
        ):
            return False

        try:
            parsed = urlsplit(url)
            return bool(
                parsed.scheme in {"http", "https"}
                and parsed.hostname
                and parsed.username is None
            )
        except ValueError:
            return False

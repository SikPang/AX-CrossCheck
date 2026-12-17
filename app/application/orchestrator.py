import asyncio
from time import perf_counter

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

        try:
            async with asyncio.timeout(job.timeout_seconds):
                result = await provider.execute(job)

        except TimeoutError:
            return self._failure(job, ProviderErrorCode.TIMEOUT, started)

        except asyncio.CancelledError:
            raise

        except Exception:
            return self._failure(job, ProviderErrorCode.MODEL_CALL_FAILED, started)

        if not isinstance(result, ProviderResult):
            return self._failure(job, ProviderErrorCode.INCOMPLETE_RESPONSE, started)

        error = self._validate_result(job, result)

        if error is not None:
            return self._failure(job, error, started, result)

        return result

    @staticmethod
    def _failure(job: VerifiedJobInput, code: ProviderErrorCode, started: float, result: ProviderResult | None = None) -> ProviderResult:
        return ProviderResult(
            outcome=code,
            error_code=code,
            requested_model=job.options.model,
            requested_effort=job.options.reasoning_effort,
            reported_model=result.reported_model if result is not None else None,
            reported_effort=result.reported_effort if result is not None else None,
            token_usage=result.token_usage if result is not None else None,
            evidence=result.evidence if result is not None else WebEvidence(),
            duration_seconds=perf_counter() - started,
        )

    @staticmethod
    def _validate_result(job: VerifiedJobInput, result: ProviderResult) -> ProviderErrorCode | None:
        if result.requested_model != job.options.model:
            return ProviderErrorCode.MODEL_MISMATCH

        if result.requested_effort != job.options.reasoning_effort:
            return ProviderErrorCode.REASONING_EFFORT_MISMATCH

        if result.outcome != "b_complete":
            return None

        if result.reported_model is not None and result.reported_model != job.options.model:
            return ProviderErrorCode.MODEL_MISMATCH

        if result.reported_effort is not None and result.reported_effort != job.options.reasoning_effort.value:
            return ProviderErrorCode.REASONING_EFFORT_MISMATCH

        evidence = result.evidence

        web_tool_called = any(
            event.tool_name in {"web_search", "web_fetch"}
            for event in evidence.tool_events
        )

        if not job.options.web_search:
            if evidence.search_performed is True or evidence.page_fetch_performed is True or web_tool_called:
                return ProviderErrorCode.WEB_SEARCH_FAILED

        for event in evidence.tool_events:
            if event.status != "completed":
                continue

            if event.tool_name == "web_search" and evidence.search_performed is False:
                return ProviderErrorCode.WEB_SEARCH_FAILED

            if event.tool_name == "web_fetch" and evidence.page_fetch_performed is False:
                return ProviderErrorCode.WEB_SEARCH_FAILED

        return None
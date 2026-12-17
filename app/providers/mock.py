import asyncio
from time import perf_counter

from app.domain.enums import ProviderErrorCode
from app.domain.models import ProviderResult, VerifiedJobInput


class MockProvider:
    def __init__(self, delay_seconds: float = 0, error_code: ProviderErrorCode | None = None):  # fmt: skip
        self.delay_seconds = delay_seconds
        self.error_code = error_code

    async def execute(self, job: VerifiedJobInput) -> ProviderResult:
        started = perf_counter()

        await asyncio.sleep(self.delay_seconds)

        return ProviderResult(
            outcome=self.error_code or "b_complete",
            answer="Mock response" if self.error_code is None else None,
            error_code=self.error_code,
            requested_model=job.options.model,
            requested_effort=job.options.reasoning_effort,
            duration_seconds=perf_counter() - started,
        )

from typing import Protocol

from app.domain.models import ProviderResult, VerifiedJobInput


class ProviderPort(Protocol):
    async def execute(self, job: VerifiedJobInput) -> ProviderResult:
        """Run one independent request from the verified job.

        The caller enforces the execution budget. On cancellation, stop and
        clean up local I/O and subprocesses, then re-raise CancelledError.
        Normalize web tool names to web_search, web_fetch, or find_in_page.
        """
        ...

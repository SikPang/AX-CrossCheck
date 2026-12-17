from typing import Protocol

from app.domain.models import ProviderResult, VerifiedJobInput


class ProviderPort(Protocol):
    async def execute(self, job: VerifiedJobInput) -> ProviderResult: ...

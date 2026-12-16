from pydantic import BaseModel, ConfigDict, StrictBool, model_validator, Field, field_validator
from enum import StrEnum
from typing import Self, Literal
from uuid import UUID

class Provider(StrEnum):
    GPT = "gpt"
    CLAUDE = "claude"


class ReasoningEffort(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"

class ProviderOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Provider
    model: str
    reasoning_effort: ReasoningEffort = ReasoningEffort.MEDIUM
    web_search: StrictBool = False

    @model_validator(mode="after")
    def validate_provider_model(self) -> Self:
        allowed_models = {
            Provider.GPT: "gpt-6.1-sol",
            Provider.CLAUDE: "claude-sonnet-5-5",
        }

        if self.model != allowed_models[self.provider]:
            raise ValueError("Invalid provider-model combination")

        return self

class VerifiedJobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    question: str
    context: Literal[""]
    options: ProviderOptions
    timeout_seconds: float = Field(
        gt=0, le=90, strict=True, allow_inf_nan=False
    )

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question must not be blank")

        if len(value.encode("utf-8")) > 8192:
            raise ValueError("Question exceeds 8192 bytes")

        return value
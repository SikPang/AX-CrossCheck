from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from app.domain.enums import Provider, ProviderErrorCode, ReasoningEffort


def validate_utf8(value: str) -> str:
    value.encode("utf-8")
    return value


Utf8Text = Annotated[str, AfterValidator(validate_utf8)]


class ProviderOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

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
    model_config = ConfigDict(extra="forbid", frozen=True)

    job_id: UUID
    question: str
    context: Literal[""]
    options: ProviderOptions
    timeout_seconds: float = Field(gt=0, le=90, strict=True, allow_inf_nan=False)

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question must not be blank")

        if len(value.encode("utf-8")) > 8192:
            raise ValueError("Question exceeds 8192 bytes")

        return value


class WebToolEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_name: str
    status: str
    target_url: str | None = None


class WebSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: Utf8Text | None = None
    url: Utf8Text | None = None


class WebEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    search_performed: StrictBool | None = None
    page_fetch_performed: StrictBool | None = None

    tool_events: tuple[WebToolEvent, ...] = ()
    sources: tuple[WebSource, ...] = ()
    claim_status: str | None = None


class TokenUsage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    input_tokens: int | None = Field(None, ge=0, strict=True)
    output_tokens: int | None = Field(None, ge=0, strict=True)
    total_tokens: int | None = Field(None, ge=0, strict=True)


class ProviderResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["b_complete"] | ProviderErrorCode
    error_code: ProviderErrorCode | None = None

    evidence: WebEvidence = Field(default_factory=WebEvidence)
    token_usage: TokenUsage | None = None

    answer: Utf8Text | None = None

    requested_model: str
    reported_model: Utf8Text | None = None

    requested_effort: ReasoningEffort
    reported_effort: Utf8Text | None = None

    duration_seconds: float = Field(ge=0, strict=True, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if self.outcome == "b_complete":
            if not self.answer or not self.answer.strip():
                raise ValueError("Success requires an answer")

            if self.error_code is not None:
                raise ValueError("Success cannot have an error")

        else:
            if not self.error_code or self.error_code != self.outcome:
                raise ValueError("Failure requires a matching error code")

            if self.answer is not None:
                raise ValueError("Failure cannot have an answer")

        return self

    @field_validator("answer")
    @classmethod
    def validate_answer(cls, value: str | None) -> str | None:
        if value is not None:
            value.encode("utf-8")

        return value

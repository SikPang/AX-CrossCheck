from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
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

    tool_name: Utf8Text
    status: Utf8Text
    target_url: Utf8Text | None = None


class WebSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: Utf8Text | None = None
    url: Utf8Text | None = None
    source_type: Utf8Text | None = None


def is_identifiable_web_url(url: str | None) -> bool:
    if (
        not url
        or len(url) > 4096
        or any(char.isspace() or ord(char) < 32 for char in url)
    ):
        return False

    try:
        parsed = urlsplit(validate_utf8(url))
        return bool(
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and parsed.username is None
        )
    except ValueError:
        return False


class WebEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    search_performed: StrictBool | None = None
    page_fetch_performed: StrictBool | None = None

    tool_events: tuple[WebToolEvent, ...] = ()
    sources: tuple[WebSource, ...] = ()
    claim_status: Utf8Text | None = None


class TokenUsage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    input_tokens: int | None = Field(None, ge=0, strict=True)
    output_tokens: int | None = Field(None, ge=0, strict=True)
    total_tokens: int | None = Field(None, ge=0, strict=True)


class ProviderResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["b_complete"] | ProviderErrorCode
    error_code: ProviderErrorCode | None = None
    contract_error: ProviderErrorCode | None = None

    evidence: WebEvidence = Field(default_factory=WebEvidence)
    token_usage: TokenUsage | None = None

    answer: Utf8Text | None = None

    requested_model: Utf8Text
    reported_model: Utf8Text | None = None

    requested_effort: ReasoningEffort
    reported_effort: Utf8Text | None = None

    duration_seconds: float = Field(ge=0, strict=True, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if self.outcome == "b_complete":
            if not self.answer or not self.answer.strip():
                raise ValueError("Success requires an answer")

            if self.error_code is not None or self.contract_error is not None:
                raise ValueError("Success cannot have an error")

        else:
            if not self.error_code or self.error_code != self.outcome:
                raise ValueError("Failure requires a matching error code")

            if self.answer is not None:
                raise ValueError("Failure cannot have an answer")

        return self

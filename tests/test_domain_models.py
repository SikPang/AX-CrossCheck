from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.domain.enums import JobState, Provider, ProviderErrorCode, ReasoningEffort
from app.domain.models import (
    ProviderOptions,
    ProviderResult,
    TokenUsage,
    VerifiedJobInput,
    WebEvidence,
    WebSource,
    WebToolEvent,
)


@pytest.fixture
def job_data() -> dict[str, object]:
    return {
        "job_id": uuid4(),
        "question": "Test question",
        "context": "",
        "options": {"provider": "gpt", "model": "gpt-6.1-sol"},
        "timeout_seconds": 90,
    }


@pytest.fixture
def result_data() -> dict[str, object]:
    return {
        "requested_model": "gpt-6.1-sol",
        "requested_effort": "high",
        "duration_seconds": 0,
    }


@pytest.fixture
def result_with_evidence(result_data: dict[str, object]) -> ProviderResult:
    return ProviderResult.model_validate(
        {
            **result_data,
            "outcome": "b_complete",
            "answer": "Synthetic answer",
            "token_usage": {"output_tokens": 3},
            "evidence": {
                "search_performed": True,
                "tool_events": [{"tool_name": "web_search", "status": "completed"}],
                "sources": [
                    {"title": "Original source", "url": "https://example.test"}
                ],
            },
        }
    )


def test_provider_options_defaults() -> None:
    options = ProviderOptions(provider=Provider.GPT, model="gpt-6.1-sol")

    assert options.reasoning_effort is ReasoningEffort.MEDIUM
    assert options.web_search is False


def test_provider_options_preserve_explicit_values() -> None:
    options = ProviderOptions.model_validate(
        {
            "provider": "claude",
            "model": "claude-sonnet-5-5",
            "reasoning_effort": "max",
            "web_search": True,
        }
    )

    assert options.provider is Provider.CLAUDE
    assert options.model == "claude-sonnet-5-5"
    assert options.reasoning_effort is ReasoningEffort.MAX
    assert options.web_search is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("provider", "other"),
        ("model", "claude-sonnet-5-5"),
        ("reasoning_effort", "unknown"),
        ("web_search", "false"),
        ("web_search", 1),
        ("extra_option", True),
    ],
)
def test_provider_options_reject_invalid_values(field: str, value: object) -> None:
    data = {"provider": "gpt", "model": "gpt-6.1-sol"}

    with pytest.raises(ValidationError):
        ProviderOptions.model_validate({**data, field: value})


def test_verified_job_preserves_question_through_json(
    job_data: dict[str, object],
) -> None:
    question = " \t가\u1100\u1161\r\ncafe\u0301\né😀\n  "

    job = VerifiedJobInput.model_validate({**job_data, "question": question})
    restored = VerifiedJobInput.model_validate_json(job.model_dump_json())

    assert job.question == restored.question == question
    assert restored.question.encode("utf-8") == question.encode("utf-8")


@pytest.mark.parametrize(
    ("question", "byte_count"),
    [
        pytest.param("a" * 8191, 8191, id="ascii-below-limit"),
        pytest.param("가" * 2730 + "ab", 8192, id="hangul-at-limit"),
        pytest.param("😀" * 2048, 8192, id="emoji-at-limit"),
    ],
)
def test_verified_job_accepts_question_within_utf8_limit(
    job_data: dict[str, object], question: str, byte_count: int
) -> None:
    assert len(question.encode("utf-8")) == byte_count
    assert (
        VerifiedJobInput.model_validate({**job_data, "question": question}).question
        == question
    )


@pytest.mark.parametrize(
    "question",
    [
        pytest.param("a" * 8193, id="ascii"),
        pytest.param("가" * 2731, id="hangul"),
        pytest.param("😀" * 2048 + " ", id="emoji-and-trailing-space"),
    ],
)
def test_verified_job_rejects_question_one_byte_over_limit(
    job_data: dict[str, object], question: str
) -> None:
    assert len(question.encode("utf-8")) == 8193

    with pytest.raises(ValidationError, match="Question exceeds 8192 bytes"):
        VerifiedJobInput.model_validate({**job_data, "question": question})


@pytest.mark.parametrize(
    "question",
    [
        pytest.param("", id="empty"),
        pytest.param(" \r\n\t\u3000", id="whitespace-only"),
        pytest.param("invalid\ud800", id="invalid-unicode"),
        pytest.param(b"\xff", id="invalid-utf8-bytes"),
        pytest.param(123, id="non-text"),
    ],
)
def test_verified_job_rejects_invalid_questions(
    job_data: dict[str, object], question: object
) -> None:
    with pytest.raises(ValidationError) as error:
        VerifiedJobInput.model_validate({**job_data, "question": question})

    assert error.value.errors()[0]["loc"] == ("question",)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("job_id", "bad-id"),
        ("context", " "),
        ("context", None),
        ("initial_answer", "draft"),
    ],
)
def test_verified_job_rejects_invalid_input_fields(
    job_data: dict[str, object], field: str, value: object
) -> None:
    with pytest.raises(ValidationError) as error:
        VerifiedJobInput.model_validate({**job_data, field: value})

    assert error.value.errors()[0]["loc"] == (field,)


@pytest.mark.parametrize("timeout", [0.001, 90])
def test_verified_job_accepts_positive_timeout_up_to_limit(
    job_data: dict[str, object], timeout: float
) -> None:
    job = VerifiedJobInput.model_validate({**job_data, "timeout_seconds": timeout})

    assert job.timeout_seconds == timeout


@pytest.mark.parametrize(
    "timeout", [0, -0.001, 90.001, float("nan"), float("inf"), "90", True]
)
def test_verified_job_rejects_invalid_timeouts(
    job_data: dict[str, object], timeout: object
) -> None:
    with pytest.raises(ValidationError) as error:
        VerifiedJobInput.model_validate({**job_data, "timeout_seconds": timeout})

    assert error.value.errors()[0]["loc"] == ("timeout_seconds",)


def test_verified_job_rejects_context_assignment(
    job_data: dict[str, object],
) -> None:
    job = VerifiedJobInput.model_validate(job_data)

    with pytest.raises(ValidationError, match="frozen_instance"):
        job.context = "unexpected context"  # type: ignore[assignment]

    assert job.context == ""


def test_verified_job_rejects_nested_provider_options_assignment(
    job_data: dict[str, object],
) -> None:
    job = VerifiedJobInput.model_validate(job_data)

    with pytest.raises(ValidationError, match="frozen_instance"):
        job.options.model = "claude-sonnet-5-5"

    assert job.options.model == "gpt-6.1-sol"


def test_success_result_preserves_answer_and_unreported_metadata(
    result_data: dict[str, object],
) -> None:
    answer = "  합성 답변 😀\r\ncafe\u0301\n"
    result = ProviderResult.model_validate(
        {**result_data, "outcome": "b_complete", "answer": answer}
    )
    restored = ProviderResult.model_validate_json(result.model_dump_json())

    assert restored.outcome == "b_complete"
    assert restored.answer == answer
    assert restored.error_code is None
    assert restored.contract_error is None
    assert restored.requested_model == "gpt-6.1-sol"
    assert restored.requested_effort is ReasoningEffort.HIGH
    assert restored.reported_model is None
    assert restored.reported_effort is None
    assert restored.token_usage is None
    assert restored.evidence == WebEvidence()
    assert restored.evidence.search_performed is None
    assert restored.evidence.page_fetch_performed is None
    assert restored.evidence.claim_status is None
    assert restored.duration_seconds == 0


def test_result_distinguishes_reported_values_from_missing_metadata(
    result_data: dict[str, object],
) -> None:
    result = ProviderResult.model_validate(
        {
            **result_data,
            "outcome": "b_complete",
            "answer": "Synthetic answer",
            "reported_model": "gpt-6.1-sol",
            "reported_effort": "high",
            "token_usage": {"input_tokens": 0, "output_tokens": 3},
            "evidence": {"search_performed": False, "page_fetch_performed": False},
        }
    )
    restored = ProviderResult.model_validate_json(result.model_dump_json())

    assert restored.reported_model == "gpt-6.1-sol"
    assert restored.reported_effort == "high"
    assert restored.token_usage is not None
    assert restored.token_usage.input_tokens == 0
    assert restored.token_usage.output_tokens == 3
    assert restored.token_usage.total_tokens is None
    assert restored.evidence.search_performed is False
    assert restored.evidence.page_fetch_performed is False


@pytest.mark.parametrize(
    ("metadata", "location"),
    [
        pytest.param(
            {"requested_model": "invalid\ud800"},
            ("requested_model",),
            id="requested-model",
        ),
        pytest.param(
            {"reported_model": "invalid\ud800"},
            ("reported_model",),
            id="reported-model",
        ),
        pytest.param(
            {"reported_effort": "invalid\udfff"},
            ("reported_effort",),
            id="reported-effort",
        ),
        pytest.param(
            {"evidence": {"sources": [{"title": "invalid\ud800"}]}},
            ("evidence", "sources", 0, "title"),
            id="source-title",
        ),
        pytest.param(
            {"evidence": {"sources": [{"url": "https://example.test/\udfff"}]}},
            ("evidence", "sources", 0, "url"),
            id="source-url",
        ),
        pytest.param(
            {"evidence": {"sources": [{"source_type": "invalid\ud800"}]}},
            ("evidence", "sources", 0, "source_type"),
            id="source-type",
        ),
        pytest.param(
            {"evidence": {"claim_status": "invalid\udfff"}},
            ("evidence", "claim_status"),
            id="claim-status",
        ),
    ],
)
def test_result_rejects_metadata_that_cannot_be_encoded_as_utf8(
    result_data: dict[str, object],
    metadata: dict[str, object],
    location: tuple[str | int, ...],
) -> None:
    with pytest.raises(ValidationError) as error:
        ProviderResult.model_validate(
            {**result_data, "outcome": "b_complete", "answer": "Answer", **metadata}
        )

    assert [(item["loc"], item["type"]) for item in error.value.errors()] == [
        (location, "value_error")
    ]


@pytest.mark.parametrize("field", ["tool_name", "status", "target_url"])
def test_result_rejects_web_tool_event_fields_that_cannot_be_encoded_as_utf8(
    result_data: dict[str, object], field: str
) -> None:
    event = {"tool_name": "web_search", "status": "completed", field: "invalid\ud800"}

    with pytest.raises(ValidationError) as error:
        ProviderResult.model_validate(
            {
                **result_data,
                "outcome": "b_complete",
                "answer": "Answer",
                "evidence": {"tool_events": [event]},
            }
        )

    assert [(item["loc"], item["type"]) for item in error.value.errors()] == [
        (("evidence", "tool_events", 0, field), "value_error")
    ]


def test_result_preserves_valid_unicode_source_metadata_through_json(
    result_data: dict[str, object],
) -> None:
    title = "참고 자료 cafe\u0301 😀"
    url = "https://example.test/자료"
    source_type = "공식 문서"
    result = ProviderResult.model_validate(
        {
            **result_data,
            "outcome": "b_complete",
            "answer": "Answer",
            "evidence": {
                "sources": [{"title": title, "url": url, "source_type": source_type}]
            },
        }
    )
    restored = ProviderResult.model_validate_json(result.model_dump_json())

    assert restored.evidence.sources[0].title == title
    assert restored.evidence.sources[0].url == url
    assert restored.evidence.sources[0].source_type == source_type


@pytest.mark.parametrize("code", list(ProviderErrorCode))
def test_failure_result_round_trips_with_matching_error_code(
    result_data: dict[str, object], code: ProviderErrorCode
) -> None:
    result = ProviderResult.model_validate(
        {**result_data, "outcome": code.value, "error_code": code.value}
    )
    payload = result.model_dump(mode="json")
    restored = ProviderResult.model_validate(payload)

    assert payload["outcome"] == payload["error_code"] == code.value
    assert restored.outcome is restored.error_code is code
    assert restored.answer is None
    assert restored.contract_error is None


def test_failure_result_round_trips_with_primary_and_contract_errors(
    result_data: dict[str, object],
) -> None:
    result = ProviderResult.model_validate(
        {
            **result_data,
            "outcome": "usage_limit",
            "error_code": "usage_limit",
            "contract_error": "model_mismatch",
        }
    )
    restored = ProviderResult.model_validate_json(result.model_dump_json())

    assert restored.outcome is restored.error_code is ProviderErrorCode.USAGE_LIMIT
    assert restored.contract_error is ProviderErrorCode.MODEL_MISMATCH
    assert restored.answer is None


@pytest.mark.parametrize(
    ("outcome", "answer", "message"),
    [
        ("b_complete", "Answer", "Success cannot have an error"),
        ("usage_limit", None, "Failure requires a matching error code"),
    ],
)
def test_result_rejects_contract_error_without_primary_failure(
    result_data: dict[str, object], outcome: str, answer: str | None, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        ProviderResult.model_validate(
            {
                **result_data,
                "outcome": outcome,
                "answer": answer,
                "contract_error": "model_mismatch",
            }
        )


@pytest.mark.parametrize(
    ("outcome", "answer", "error_code"),
    [
        ("b_complete", None, None),
        ("b_complete", "", None),
        ("b_complete", " \t\r\n", None),
        ("b_complete", "Answer", ProviderErrorCode.TIMEOUT),
        (ProviderErrorCode.TIMEOUT, None, None),
        (ProviderErrorCode.TIMEOUT, None, ProviderErrorCode.USAGE_LIMIT),
        (ProviderErrorCode.TIMEOUT, "Partial answer", ProviderErrorCode.TIMEOUT),
        (ProviderErrorCode.TIMEOUT, "", ProviderErrorCode.TIMEOUT),
        (JobState.COMPLETED, "Answer", None),
    ],
)
def test_provider_result_rejects_inconsistent_outcomes(
    result_data: dict[str, object],
    outcome: str,
    answer: str | None,
    error_code: ProviderErrorCode | None,
) -> None:
    with pytest.raises(ValidationError):
        ProviderResult.model_validate(
            {
                **result_data,
                "outcome": outcome,
                "answer": answer,
                "error_code": error_code,
            }
        )


@pytest.mark.parametrize("duration", [-0.001, float("nan"), float("inf"), "0", False])
def test_provider_result_rejects_invalid_duration(
    result_data: dict[str, object], duration: object
) -> None:
    with pytest.raises(ValidationError) as error:
        ProviderResult.model_validate(
            {
                **result_data,
                "outcome": "b_complete",
                "answer": "Answer",
                "duration_seconds": duration,
            }
        )

    assert error.value.errors()[0]["loc"] == ("duration_seconds",)


@pytest.mark.parametrize("field", ["input_tokens", "output_tokens", "total_tokens"])
@pytest.mark.parametrize("value", [-1, "0", True, 0.0])
def test_token_usage_rejects_negative_and_non_integer_counts(
    field: str, value: object
) -> None:
    with pytest.raises(ValidationError) as error:
        TokenUsage.model_validate({field: value})

    assert error.value.errors()[0]["loc"] == (field,)


def test_success_result_rejects_error_assignment(
    result_data: dict[str, object],
) -> None:
    result = ProviderResult.model_validate(
        {**result_data, "outcome": "b_complete", "answer": "Answer"}
    )

    with pytest.raises(ValidationError, match="frozen_instance"):
        result.error_code = ProviderErrorCode.TIMEOUT

    assert result.error_code is None


def test_success_result_rejects_answer_that_cannot_be_serialized(
    result_data: dict[str, object],
) -> None:
    with pytest.raises(ValidationError) as error:
        ProviderResult.model_validate(
            {**result_data, "outcome": "b_complete", "answer": "invalid\ud800"}
        )

    assert error.value.errors()[0]["loc"] == ("answer",)


def test_result_rejects_assignment_to_nested_evidence_and_token_usage(
    result_with_evidence: ProviderResult,
) -> None:
    evidence = result_with_evidence.evidence
    token_usage = result_with_evidence.token_usage
    assert token_usage is not None

    with pytest.raises(ValidationError, match="frozen_instance"):
        evidence.search_performed = False
    with pytest.raises(ValidationError, match="frozen_instance"):
        evidence.tool_events[0].status = "failed"
    with pytest.raises(ValidationError, match="frozen_instance"):
        evidence.sources[0].title = "Replaced source"
    with pytest.raises(ValidationError, match="frozen_instance"):
        token_usage.output_tokens = 4

    assert evidence.search_performed is True
    assert evidence.tool_events[0].status == "completed"
    assert evidence.sources[0].title == "Original source"
    assert token_usage.output_tokens == 3


def test_evidence_tuples_survive_json_round_trip(
    result_with_evidence: ProviderResult,
) -> None:
    payload = result_with_evidence.model_dump(mode="json")
    assert isinstance(payload["evidence"]["tool_events"], list)
    assert isinstance(payload["evidence"]["sources"], list)

    result = ProviderResult.model_validate_json(result_with_evidence.model_dump_json())
    evidence = result.evidence
    assert isinstance(evidence.tool_events, tuple)
    assert isinstance(evidence.sources, tuple)

    with pytest.raises(TypeError):
        evidence.tool_events[0] = WebToolEvent(tool_name="web_search", status="failed")  # type: ignore[index]
    with pytest.raises(TypeError):
        evidence.sources[0] = WebSource(title="Replaced source")  # type: ignore[index]

    assert evidence == result_with_evidence.evidence

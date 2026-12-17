from enum import StrEnum


class Provider(StrEnum):
    GPT = "gpt"
    CLAUDE = "claude"


class ReasoningEffort(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


class JobState(StrEnum):
    QUEUED = "queued"
    CLAIMED = "claimed"
    COMPLETED = "completed"
    EXPIRED = "expired"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class ProviderErrorCode(StrEnum):
    TIMEOUT = "timeout"
    AUTHENTICATION_FAILED = "authentication_failed"
    USAGE_LIMIT = "usage_limit"
    BILLING_BLOCKED = "billing_blocked"
    MODEL_CALL_FAILED = "model_call_failed"
    INCOMPLETE_RESPONSE = "incomplete_response"
    UNSUPPORTED_MODEL = "unsupported_model"
    UNSUPPORTED_EFFORT = "unsupported_effort"
    MODEL_MISMATCH = "model_mismatch"
    REASONING_EFFORT_MISMATCH = "reasoning_effort_mismatch"
    WEB_SEARCH_FAILED = "web_search_failed"

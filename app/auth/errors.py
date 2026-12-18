from enum import StrEnum


class AuthErrorCode(StrEnum):
    LOGIN_REQUIRED = "login_required"
    ACCESS_DENIED = "access_denied"
    PLAN_SCOPE_MISSING = "chatgpt_plan_scope_missing"
    TOKEN_EXPIRED = "token_expired"
    INVALID_GRANT = "invalid_grant"
    INVALID_CLIENT = "invalid_client"
    INVALID_TOKEN_RESPONSE = "invalid_token_response"
    INVALID_ID_TOKEN = "id_token_validation_failed"
    ACCOUNT_MISMATCH = "different_account_for_saved_client"
    INVALID_STATE = "invalid_state"
    CLIENT_MISMATCH = "client_id_mismatch"
    INVALID_CALLBACK = "invalid_callback"
    INCOMPLETE_AUTHORIZATION = "incomplete_authorization"
    CALLBACK_TIMEOUT = "callback_timeout"
    CALLBACK_UNAVAILABLE = "callback_unavailable"
    BROWSER_OPEN_FAILED = "browser_open_failed"
    PROFILE_BUSY = "profile_in_use"
    UNSAFE_PROFILE = "unsafe_local_permissions"
    INVALID_PROFILE = "invalid_local_profile"
    PROFILE_IO = "profile_io_failed"
    AUTH_TIMEOUT = "auth_timeout"
    AUTH_UNAVAILABLE = "auth_unavailable"
    AUTH_FAILED = "authentication_failed"


class AuthError(Exception):
    # 오류 메시지에 허용 목록의 코드와 HTTP 상태만 포함.
    def __init__(self, code: AuthErrorCode, *, status: int | None = None) -> None:
        self.code = code
        self.status = status
        super().__init__(
            code.value if status is None else f"{code.value} (HTTP {status})"
        )

import asyncio
import base64
import hashlib
import json
import math
import secrets
import webbrowser
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from time import time
from urllib.parse import urlencode

import httpx
import jwt

from app.auth.errors import AuthError, AuthErrorCode
from app.auth.loopback import Callback, listen_for_callback
from app.auth.profile import (
    DYNAMIC_CLIENT,
    LocalProfile,
    ProfileRecord,
    TokenSet,
    _ProfileSession,
    finish_before_cancellation,
    valid_token,
)

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"

_MAX_AUTH_RESPONSE = 256 * 1024
_REFRESH_MARGIN = 30
_TERMINAL_REFRESH_ERRORS = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}


# PKCE S256 challenge의 URL-safe Base64 인코딩.
def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# 최초 등록에는 동적 ID, 재인증에는 발급 ID와 검증된 계정 힌트 사용.
def _authorization_url(
    profile: ProfileRecord,
    redirect_uri: str,
    state: str,
    nonce: str,
    verifier: str,
    *,
    reconsent: bool,
) -> str:
    params = {
        "client_id": profile.client_id or DYNAMIC_CLIENT,
        "ext_agent_host_id": profile.host_id.urn,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": pkce_challenge(verifier),
    }
    if profile.client_id is None:
        params["agent_name_hint"] = "CrossCheck AI"
    else:
        if profile.tokens is not None:
            params["id_token_hint"] = profile.tokens.id_token.get_secret_value()
        if reconsent:
            params["prompt"] = "consent"
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


# 브라우저 시작을 이벤트 루프 밖에서 실행.
async def _open_browser(url: str) -> bool:
    return await asyncio.to_thread(webbrowser.open, url)


# 일시 장애와 토큰 폐기가 필요한 갱신 실패를 구분.
def _oauth_error(status: int, payload: object, *, refreshing: bool) -> AuthError:
    error = payload.get("error") if isinstance(payload, dict) else None
    code = error.get("code") if isinstance(error, dict) else error
    if status == 429 or status >= 500:
        mapped = AuthErrorCode.AUTH_UNAVAILABLE
    elif refreshing and isinstance(code, str) and code in _TERMINAL_REFRESH_ERRORS:
        mapped = AuthErrorCode.TOKEN_EXPIRED
    elif code == "invalid_grant":
        mapped = AuthErrorCode.INVALID_GRANT
    elif code == "invalid_client":
        mapped = AuthErrorCode.INVALID_CLIENT
    else:
        mapped = AuthErrorCode.AUTH_FAILED
    return AuthError(mapped, status=status)


# 발급된 구독 범위와 만료 시각을 보존하고, 갱신 시 교체 Refresh Token 필수.
def _token_set(
    payload: dict[str, object],
    *,
    received_at: float,
    previous_id_token: str | None = None,
) -> TokenSet:
    access_token = payload.get("access_token")
    refresh_token = payload.get("refresh_token")
    id_token = (
        previous_id_token if previous_id_token is not None else payload.get("id_token")
    )
    token_type = payload.get("token_type")
    scope = payload.get("scope")
    expires_in = payload.get("expires_in")
    if (
        not valid_token(access_token)
        or not isinstance(token_type, str)
        or token_type.lower() != "bearer"
        or not isinstance(scope, str)
        or type(expires_in) is not int
        or expires_in <= 0
        or expires_in > 2**53
    ):
        raise AuthError(AuthErrorCode.INVALID_TOKEN_RESPONSE)

    scopes = frozenset(scope.split())
    if (
        previous_id_token is not None
        or "offline_access" in scopes
        or refresh_token is not None
    ) and not valid_token(refresh_token):
        raise AuthError(AuthErrorCode.INVALID_TOKEN_RESPONSE)
    if not valid_token(id_token):
        raise AuthError(AuthErrorCode.INVALID_ID_TOKEN)

    return TokenSet.model_validate(
        {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "id_token": id_token,
            "scopes": scopes,
            "expires_at": received_at + expires_in,
        }
    )


# 동일 kid의 키가 하나뿐인지 확인하고 서명 검증용 RSA 공개 키만 허용.
def _signing_key(jwks: dict[str, object], kid: str) -> jwt.PyJWK:
    rows = jwks.get("keys")
    if not isinstance(rows, list):
        raise jwt.InvalidTokenError()
    matches = [row for row in rows if isinstance(row, dict) and row.get("kid") == kid]
    if len(matches) != 1:
        raise jwt.InvalidTokenError()
    key = matches[0]
    operations = key.get("key_ops")
    if (
        key.get("kty") != "RSA"
        or key.get("alg") not in (None, "RS256")
        or key.get("use") not in (None, "sig")
        or (
            operations is not None
            and (not isinstance(operations, list) or "verify" not in operations)
        )
    ):
        raise jwt.InvalidTokenError()
    signing_key = jwt.PyJWK.from_dict(key, algorithm="RS256")
    if signing_key.key.key_size < 2048:
        raise jwt.InvalidTokenError()
    return signing_key


class ChatGPTAuth:
    # HTTP 클라이언트와 브라우저 실행을 주입해 인증 I/O의 수명 관리.
    def __init__(
        self,
        client: httpx.AsyncClient,
        profile: LocalProfile | None = None,
        *,
        open_browser: Callable[[str], Awaitable[bool]] = _open_browser,
    ) -> None:
        self._client = client
        self._profile = profile if profile is not None else LocalProfile()
        self._open_browser = open_browser

    # 루프백 로그인과 ID 토큰 검증을 마친 뒤 계정 원자적 저장. 반환값은 구독 권한 여부.
    async def sign_in(self, *, reconsent: bool = False, timeout: float = 300) -> bool:
        async with self._profile.locked() as session:
            profile = await session.read()
            if profile is None:
                profile = ProfileRecord()
                await session.write(profile)

            state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
            async with listen_for_callback(state, profile.client_id) as (
                redirect_uri,
                pending,
            ):
                url = _authorization_url(
                    profile, redirect_uri, state, nonce, verifier, reconsent=reconsent
                )
                try:
                    async with asyncio.timeout(timeout):
                        if not await self._open_browser(url):
                            raise AuthError(AuthErrorCode.BROWSER_OPEN_FAILED)
                        callback = await pending
                except TimeoutError:
                    raise AuthError(AuthErrorCode.CALLBACK_TIMEOUT) from None
                except (OSError, webbrowser.Error):
                    raise AuthError(AuthErrorCode.BROWSER_OPEN_FAILED) from None

            if isinstance(callback, AuthError):
                raise callback
            tokens = await self._exchange_code(
                session, profile, callback, redirect_uri, verifier
            )
            subject = await self._verify_id_token(
                tokens.id_token.get_secret_value(), callback.client_id, nonce
            )
            if profile.subject is not None and subject != profile.subject:
                raise AuthError(AuthErrorCode.ACCOUNT_MISMATCH)

            await session.write(
                ProfileRecord(
                    host_id=profile.host_id,
                    client_id=callback.client_id,
                    subject=subject,
                    tokens=tokens,
                )
            )
            return PLAN_SCOPE in tokens.scopes

    # 잠금 안에서 최신 저장 상태를 읽고, 권한과 만료를 확인한 뒤 GPTProvider용 토큰 반환.
    async def get_access_token(self) -> str:
        async with self._profile.locked() as session:
            profile = await session.read()
            if profile is None or profile.tokens is None:
                raise AuthError(AuthErrorCode.LOGIN_REQUIRED)

            tokens = profile.tokens
            if PLAN_SCOPE not in tokens.scopes:
                raise AuthError(AuthErrorCode.PLAN_SCOPE_MISSING)
            if tokens.expires_at <= time() + _REFRESH_MARGIN:
                tokens = await finish_before_cancellation(
                    self._refresh(session, profile, tokens)
                )
            return tokens.access_token.get_secret_value()

    # 같은 redirect URI와 verifier로 코드 교환. invalid_grant 재시도용 발급 ID 보존.
    async def _exchange_code(
        self,
        session: _ProfileSession,
        profile: ProfileRecord,
        callback: Callback,
        redirect_uri: str,
        verifier: str,
    ) -> TokenSet:
        try:
            payload = await self._request_json(
                TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "client_id": callback.client_id,
                    "code": callback.code,
                    "code_verifier": verifier,
                    "redirect_uri": redirect_uri,
                    "resource": RESOURCE,
                },
            )
        except AuthError as error:
            if error.code is AuthErrorCode.INVALID_GRANT and profile.client_id is None:
                await session.write(
                    ProfileRecord(host_id=profile.host_id, client_id=callback.client_id)
                )
            raise
        return _token_set(payload, received_at=time())

    # 회전 토큰과 새 권한을 함께 저장하고, 확정된 폐기 오류만 기존 토큰 정리.
    async def _refresh(
        self,
        session: _ProfileSession,
        profile: ProfileRecord,
        tokens: TokenSet,
    ) -> TokenSet:
        if tokens.refresh_token is None:
            if tokens.expires_at > time():
                return tokens
            raise AuthError(AuthErrorCode.TOKEN_EXPIRED)
        if not profile.client_id:
            raise AuthError(AuthErrorCode.INVALID_PROFILE)
        try:
            payload = await self._request_json(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": profile.client_id,
                    "refresh_token": tokens.refresh_token.get_secret_value(),
                    "resource": RESOURCE,
                },
                refreshing=True,
            )
        except AuthError as error:
            if error.code is AuthErrorCode.TOKEN_EXPIRED:
                await session.write(profile.model_copy(update={"tokens": None}))
            raise
        rotated = _token_set(
            payload,
            received_at=time(),
            previous_id_token=tokens.id_token.get_secret_value(),
        )
        await session.write(profile.model_copy(update={"tokens": rotated}))
        if PLAN_SCOPE not in rotated.scopes:
            raise AuthError(AuthErrorCode.PLAN_SCOPE_MISSING)
        return rotated

    # 고정 JWKS의 RSA 키로 서명·발급자·대상·만료 검사 후 nonce와 계정 식별자 검증.
    async def _verify_id_token(self, token: str, client_id: str, nonce: str) -> str:
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
                raise jwt.InvalidTokenError()
            jwks = await self._request_json(JWKS_URL)
            claims = jwt.decode(
                token,
                _signing_key(jwks, kid),
                algorithms=["RS256"],
                issuer=ISSUER,
                audience=client_id,
                options={"require": ["iss", "aud", "exp", "sub", "nonce"]},
            )
            audience = claims["aud"]
            if (
                "azp" in claims or isinstance(audience, list) and len(audience) > 1
            ) and claims.get("azp") != client_id:
                raise jwt.InvalidTokenError()
            nonce_claim = claims["nonce"]
            subject = claims["sub"]
            expiry = claims["exp"]
            if (
                not isinstance(nonce_claim, str)
                or not secrets.compare_digest(nonce_claim.encode(), nonce.encode())
                or not isinstance(subject, str)
                or not subject.strip()
                or type(expiry) not in (int, float)
                or not math.isfinite(expiry)
            ):
                raise jwt.InvalidTokenError()
        except (jwt.PyJWTError, KeyError, ValueError, TypeError, OverflowError):
            raise AuthError(AuthErrorCode.INVALID_ID_TOKEN) from None
        return subject

    # 인증 요청의 전체 시간을 제한하고 응답을 닫은 뒤 안전한 오류만 반환.
    async def _request_json(
        self,
        url: str,
        *,
        data: dict[str, str] | None = None,
        refreshing: bool = False,
    ) -> dict[str, object]:
        request = httpx.Request(
            "GET" if data is None else "POST",
            url,
            data=data,
            headers={"Accept": "application/json"},
            extensions={"timeout": httpx.Timeout(10).as_dict()},
        )
        try:
            async with asyncio.timeout(15):
                response = await self._client.send(
                    request, auth=None, follow_redirects=False, stream=True
                )
                async with aclosing(response):
                    # 리디렉션 주소로 인증 코드를 전달하지 않고 오류 처리.
                    if response.is_redirect:
                        raise AuthError(
                            AuthErrorCode.AUTH_FAILED, status=response.status_code
                        )
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > _MAX_AUTH_RESPONSE:
                            if not response.is_success:
                                raise _oauth_error(
                                    response.status_code, None, refreshing=refreshing
                                )
                            raise AuthError(AuthErrorCode.INVALID_TOKEN_RESPONSE)
                        body.extend(chunk)
                    try:
                        payload = json.loads(body)
                    except ValueError:
                        payload = None
                    if not response.is_success:
                        raise _oauth_error(
                            response.status_code, payload, refreshing=refreshing
                        )
                    if not isinstance(payload, dict):
                        raise AuthError(AuthErrorCode.INVALID_TOKEN_RESPONSE)
                    return payload
        except (TimeoutError, httpx.TimeoutException):
            raise AuthError(AuthErrorCode.AUTH_TIMEOUT) from None
        except httpx.RequestError:
            raise AuthError(AuthErrorCode.AUTH_UNAVAILABLE) from None

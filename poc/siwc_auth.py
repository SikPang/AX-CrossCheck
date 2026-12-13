"""Local Sign in with ChatGPT authentication for PoC 1."""

import base64
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
import time
import uuid
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode

import httpx
import jwt

APP_NAME = "CrossCheck AI"
RESOURCE = "https://api.openai.com/v1"
ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
REVOCATION_URL = f"{ISSUER}/api/accounts/oauth/revoke"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
CALLBACK_PATH = "/auth/callback"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
DYNAMIC_CLIENT = "dynamic_agent_client"
INVALID_REFRESH = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}


class ProbeError(Exception):
    def __init__(
        self, stage: str, code: str, status: int | None = None, request_id: str = ""
    ) -> None:
        self.code = code
        self.status = status
        details = [f"[{stage}] {code}"]
        if status is not None:
            details.append(f"HTTP {status}")
        if re.fullmatch(r"req_[a-zA-Z0-9_-]{1,90}", request_id):
            details.append(f"request_id={request_id}")
        super().__init__(" | ".join(details))


def error_code(value: object, default: str) -> str:
    if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", value):
        return value
    return default


def api_json(response: httpx.Response, stage: str) -> dict:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not response.is_success:
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict):
            error = error.get("code")
        fallback = {
            401: "authentication_failed",
            403: "access_forbidden",
            429: "rate_or_usage_limit",
            503: "service_unavailable",
        }.get(response.status_code, "http_error")
        raise ProbeError(
            stage,
            error_code(error, fallback),
            response.status_code,
            response.headers.get("x-request-id", ""),
        )
    if not isinstance(body, dict):
        raise ProbeError(stage, "invalid_json_response")
    return body


def _check_private(info: os.stat_result, mode: int, *, directory: bool = False) -> None:
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not kind(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != mode
    ):
        raise ProbeError("저장소", "unsafe_local_permissions")


class LocalProfile:
    """One saved account per profile and one writer even during refresh rotation."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.path = directory / "profile.json"
        self.data: dict = {}

    @contextmanager
    def locked(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        _check_private(self.directory.lstat(), 0o700, directory=True)
        fd = os.open(
            self.directory / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(fd, "rb") as lock:
            _check_private(os.fstat(lock.fileno()), 0o600)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProbeError("저장소", "profile_in_use") from None
            try:
                self._load()
                yield self
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _load(self) -> None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            self.data = {}
            return
        with os.fdopen(fd, encoding="utf-8") as file:
            _check_private(os.fstat(file.fileno()), 0o600)
            try:
                self.data = json.load(file)
            except ValueError:
                raise ProbeError("저장소", "invalid_local_profile") from None
            if not isinstance(self.data, dict):
                raise ProbeError("저장소", "invalid_local_profile")

    def save(self) -> None:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.directory, delete=False
        ) as file:
            temporary = Path(file.name)
            try:
                json.dump(self.data, file)
                file.flush()
                os.fsync(file.fileno())
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _authorization_url(
    profile: dict,
    redirect_uri: str,
    state: str,
    nonce: str,
    verifier: str,
    reconsent: bool,
) -> str:
    client_id = profile.get("client_id")
    params = {
        "client_id": client_id or DYNAMIC_CLIENT,
        "ext_agent_host_id": profile["host_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": pkce_challenge(verifier),
    }
    if not client_id:
        params["agent_name_hint"] = APP_NAME
    elif reconsent:
        params["prompt"] = "consent"
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def _single(query: dict[str, list[str]], key: str) -> str:
    values = query.get(key, [])
    if len(values) > 1:
        raise ProbeError("콜백", "ambiguous_callback_parameter")
    return values[0] if values else ""


def parse_callback(
    query: dict[str, list[str]], state: str, previous_client_id: str | None
) -> tuple[str, str]:
    if not secrets.compare_digest(_single(query, "state").encode(), state.encode()):
        raise ProbeError("콜백", "invalid_state")
    error = _single(query, "error")
    if error:
        raise ProbeError("동의", error_code(error, "authorization_failed"))
    callback_id = _single(query, "client_id")
    if previous_client_id and callback_id and callback_id != previous_client_id:
        raise ProbeError("콜백", "client_id_mismatch")
    client_id = previous_client_id or callback_id
    code = _single(query, "code")
    if not code or not client_id or client_id == DYNAMIC_CLIENT:
        raise ProbeError("콜백", "incomplete_authorization")
    return code, client_id


class LoopbackServer(HTTPServer):
    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(3)
        return connection, address

    def handle_error(self, request, client_address):
        pass  # The default traceback can contain callback request data.


def _receive_code(
    profile: dict, state: str, nonce: str, verifier: str, reconsent: bool
) -> tuple[str, str, str]:
    result: tuple[str, str] | ProbeError | None = None

    class CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, _format, *args):
            pass  # The request URL contains the authorization code.

        def do_GET(self):
            nonlocal result
            path, _, query = self.path.partition("?")
            if path != CALLBACK_PATH or self.headers.get("Host") != host:
                self.send_error(404)
                return
            try:
                fields = parse_qs(query, keep_blank_values=True, max_num_fields=32)
                result = parse_callback(fields, state, profile.get("client_id"))
            except ValueError:
                self.send_error(400)
                return
            except ProbeError as exc:
                if exc.code in {"invalid_state", "ambiguous_callback_parameter"}:
                    self.send_error(400)
                    return
                result = exc
            message = (
                "브라우저 단계가 끝났어요. CrossCheck AI 터미널에서 결과를 확인하세요."
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(message.encode("utf-8"))

    with LoopbackServer(("127.0.0.1", 0), CallbackHandler) as server:
        host = f"127.0.0.1:{server.server_port}"
        redirect_uri = f"http://{host}{CALLBACK_PATH}"
        url = _authorization_url(
            profile, redirect_uri, state, nonce, verifier, reconsent
        )
        print(
            "[OAuth] 브라우저에서 로그인하고 구독 사용 권한을 확인하세요. (최대 5분)",
            flush=True,
        )
        if not webbrowser.open(url):
            raise ProbeError("OAuth", "browser_open_failed")
        server.timeout = 1
        deadline = time.monotonic() + 300
        while result is None and time.monotonic() < deadline:
            server.handle_request()
    if isinstance(result, ProbeError):
        raise result
    if result is None:
        raise ProbeError("콜백", "callback_timeout")
    code, client_id = result
    return code, client_id, redirect_uri


def _verify_id_token(
    client: httpx.Client, token: str, client_id: str, nonce: str
) -> str:
    jwks = api_json(client.get(JWKS_URL), "JWKS")
    try:
        header = jwt.get_unverified_header(token)
        keys = jwt.PyJWKSet.from_dict(jwks).keys
        matches = [
            key
            for key in keys
            if key.key_id == header.get("kid")
            and key.key_type == "RSA"
            and key.public_key_use in (None, "sig")
            and key.algorithm_name == "RS256"
        ]
        if not header.get("kid") or len(matches) != 1:
            raise jwt.InvalidTokenError()
        claims = jwt.decode(
            token,
            matches[0],
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=client_id,
            leeway=5,
            options={"require": ["iss", "aud", "exp", "sub", "nonce"]},
        )
        nonce_claim = claims["nonce"]
        if not isinstance(nonce_claim, str) or not secrets.compare_digest(
            nonce_claim.encode(), nonce.encode()
        ):
            raise jwt.InvalidTokenError()
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject:
            raise jwt.InvalidTokenError()
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise ProbeError("OAuth", "id_token_validation_failed") from None
    return subject


def _token_record(payload: dict, previous_id_token: str = "") -> dict:
    if (
        any(
            not isinstance(payload.get(key), str) or not payload[key]
            for key in ("access_token", "scope", "token_type")
        )
        or payload["token_type"].lower() != "bearer"
        or type(payload.get("expires_in")) is not int
        or payload["expires_in"] <= 0
    ):
        raise ProbeError("OAuth", "invalid_token_response")
    scopes = payload["scope"].split()
    refresh_token = payload.get("refresh_token")
    id_token = previous_id_token or payload.get("id_token")
    if not isinstance(id_token, str) or not id_token:
        raise ProbeError("OAuth", "missing_id_token")
    if "offline_access" in scopes and (
        not isinstance(refresh_token, str) or not refresh_token
    ):
        raise ProbeError("OAuth", "missing_refresh_token")
    return {
        "access_token": payload["access_token"],
        "refresh_token": refresh_token,
        "id_token": id_token,
        "scopes": scopes,
        "expires_at": time.time() + payload["expires_in"],
    }


def sign_in(
    client: httpx.Client, profile: LocalProfile, *, reconsent: bool = False
) -> dict:
    if "host_id" not in profile.data:
        profile.data["host_id"] = f"urn:uuid:{uuid.uuid4()}"
        profile.save()
    state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
    code, client_id, redirect_uri = _receive_code(
        profile.data, state, nonce, verifier, reconsent
    )
    if "client_id" not in profile.data:
        profile.data["client_id"] = client_id
        profile.save()
    print("[콜백] state와 발급된 클라이언트 ID 확인", flush=True)
    payload = api_json(
        client.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "resource": RESOURCE,
            },
        ),
        "코드 교환",
    )
    tokens = _token_record(payload)
    subject = _verify_id_token(client, tokens["id_token"], client_id, nonce)
    if profile.data.get("subject", subject) != subject:
        raise ProbeError("OAuth", "different_account_for_saved_client")
    profile.data.update(subject=subject, tokens=tokens)
    profile.save()
    print("[OAuth] ID 토큰 검증 및 로컬 저장 완료", flush=True)
    return tokens


def get_access_token(
    client: httpx.Client, profile: LocalProfile, *, announce: bool = True
) -> str:
    tokens = profile.data.get("tokens")
    if not tokens:
        raise ProbeError("OAuth", "login_required")
    if PLAN_SCOPE not in tokens["scopes"]:
        raise ProbeError("동의", "chatgpt_plan_scope_missing")
    if tokens["expires_at"] <= time.time() + 30:
        if not tokens["refresh_token"]:
            raise ProbeError("토큰 갱신", "no_refresh_token_sign_in_again")
        try:
            payload = api_json(
                client.post(
                    TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        "client_id": profile.data["client_id"],
                        "refresh_token": tokens["refresh_token"],
                        "resource": RESOURCE,
                    },
                ),
                "토큰 갱신",
            )
        except ProbeError as exc:
            if exc.code in INVALID_REFRESH:
                del profile.data["tokens"]
                profile.save()
            raise
        tokens = _token_record(payload, tokens["id_token"])
        profile.data["tokens"] = tokens
        profile.save()
        if announce:
            print("[토큰 갱신] 새 access/refresh token 저장 완료", flush=True)
        if PLAN_SCOPE not in tokens["scopes"]:
            raise ProbeError("동의", "chatgpt_plan_scope_missing")
    if announce:
        print(f"[동의] {PLAN_SCOPE} 확인", flush=True)
    return tokens["access_token"]


def sign_out(client: httpx.Client, profile: LocalProfile) -> None:
    tokens = profile.data.get("tokens", {})
    refresh_token = tokens.get("refresh_token")
    revoked = None
    if refresh_token:
        try:
            response = client.post(
                REVOCATION_URL,
                data={
                    "token": refresh_token,
                    "token_type_hint": "refresh_token",
                    "client_id": profile.data["client_id"],
                },
            )
            revoked = response.status_code == 200
        except httpx.RequestError:
            revoked = False
    profile.data.pop("tokens", None)
    profile.save()
    print("[로그아웃] 로컬 토큰 정리 완료")
    if revoked is False:
        raise ProbeError("로그아웃", "remote_revocation_unconfirmed")
    if revoked:
        print("[로그아웃] 서버 세션 폐기 확인")

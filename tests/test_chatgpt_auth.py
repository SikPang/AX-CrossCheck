import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from time import time
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth import AuthError, AuthErrorCode, ChatGPTAuth, LocalProfile
from app.auth import profile as profile_module
from app.auth.loopback import CALLBACK_PATH, parse_callback
from app.auth.profile import ProfileRecord
from app.auth.siwc import (
    AUTHORIZE_URL,
    ISSUER,
    JWKS_URL,
    PLAN_SCOPE,
    RESOURCE,
    TOKEN_URL,
    pkce_challenge,
)
from app.domain.enums import Provider, ProviderErrorCode
from app.domain.models import ProviderOptions, VerifiedJobInput
from app.providers.gpt import GPTProvider

pytestmark = pytest.mark.asyncio(loop_scope="function")
_CLIENT = "synthetic-client"
_SUBJECT = "synthetic-subject"
_SCOPES = f"openid offline_access resource.invoke {PLAN_SCOPE}"


# 테스트 전용 RSA 서명 키와 공개 JWKS 생성.
@pytest.fixture(scope="module")
def signing_key() -> tuple[rsa.RSAPrivateKey, dict[str, object]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = jwt.algorithms.RSAAlgorithm.to_jwk(
        private_key.public_key(), as_dict=True
    )
    public_key.update(kid="synthetic-key", alg="RS256", use="sig")
    return private_key, public_key


# 계정·대상·서명 검증용 합성 ID 토큰 구성.
def signed_token(key: rsa.RSAPrivateKey, **overrides: object) -> str:
    return jwt.encode(
        {
            "iss": ISSUER,
            "aud": _CLIENT,
            "sub": _SUBJECT,
            "nonce": "synthetic-nonce",
            "exp": int(time()) + 60,
            **overrides,
        },
        key,
        algorithm="RS256",
        headers={"kid": "synthetic-key"},
    )


# 토큰 엔드포인트의 합성 응답 구성.
def token_payload(**overrides: object) -> dict[str, object]:
    return {
        "token_type": "Bearer",
        "scope": _SCOPES,
        "access_token": "synthetic-access",
        "refresh_token": "synthetic-refresh",
        "expires_in": 3600,
        **overrides,
    }


# 실제 사용자 설정과 분리된 임시 프로필에 합성 토큰 저장.
async def seed_profile(
    directory: Path,
    *,
    refresh_token: str | None = "synthetic-old-refresh",
    expires_at: float = 0,
) -> LocalProfile:
    profile = LocalProfile(directory)
    record = ProfileRecord.model_validate(
        {
            "client_id": _CLIENT,
            "subject": _SUBJECT,
            "tokens": {
                "access_token": "synthetic-old-access",
                "refresh_token": refresh_token,
                "id_token": "synthetic-retained-id",
                "scopes": _SCOPES.split(),
                "expires_at": expires_at,
            },
        }
    )
    async with profile.locked() as session:
        await session.write(record)
    return profile


# 브라우저 대신 임시 루프백 주소에 합성 OAuth 콜백 전달.
async def send_callback(url: str, params: dict[str, str]) -> httpx.Response:
    async with httpx.AsyncClient(trust_env=False) as browser:
        return await browser.get(url, params=params)


# 합성 콜백과 MockTransport로 로그인 전체 흐름 실행.
async def run_sign_in(
    directory: Path,
    signing_key: tuple[rsa.RSAPrivateKey, dict[str, object]],
    *,
    scope: str = _SCOPES,
    subject: str = _SUBJECT,
    reconsent: bool = False,
) -> tuple[bool, dict[str, list[str]]]:
    private_key, public_key = signing_key
    requests: list[str] = []
    authorize: dict[str, list[str]] = {}

    async def browser(url: str) -> bool:
        parsed = urlsplit(url)
        assert parsed._replace(query="").geturl() == AUTHORIZE_URL
        authorize.update(parse_qs(parsed.query))
        callback_uri = urlsplit(authorize["redirect_uri"][0])
        assert callback_uri.scheme == "http"
        assert callback_uri.hostname == "127.0.0.1"
        assert callback_uri.path == CALLBACK_PATH
        params = {"code": "synthetic-code", "state": authorize["state"][0]}
        if authorize["client_id"] == ["dynamic_agent_client"]:
            params["client_id"] = _CLIENT

        received = await send_callback(authorize["redirect_uri"][0], params)
        assert received.status_code == 200
        assert received.headers["Cache-Control"] == "no-store"
        assert received.headers["Referrer-Policy"] == "no-referrer"
        assert "synthetic-code" not in received.text
        return True

    def transport(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        if str(request.url) == JWKS_URL:
            assert request.method == "GET"
            return httpx.Response(200, json={"keys": [public_key]})
        assert str(request.url) == TOKEN_URL
        assert request.method == "POST"
        params = parse_qs(request.content.decode())
        assert set(params) == {
            "grant_type",
            "client_id",
            "code",
            "code_verifier",
            "redirect_uri",
            "resource",
        }
        assert params["grant_type"] == ["authorization_code"]
        assert params["client_id"] == [_CLIENT]
        assert params["code"] == ["synthetic-code"]
        assert params["redirect_uri"] == authorize["redirect_uri"]
        assert params["resource"] == [RESOURCE]
        assert authorize["code_challenge"] == [
            pkce_challenge(params["code_verifier"][0])
        ]
        return httpx.Response(
            200,
            json=token_payload(
                scope=scope,
                id_token=signed_token(
                    private_key, nonce=authorize["nonce"][0], sub=subject
                ),
            ),
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(transport),
        trust_env=False,
        cookies={"session": "synthetic"},
        auth=("synthetic-user", "synthetic-password"),
    ) as client:
        enabled = await ChatGPTAuth(
            client, LocalProfile(directory), open_browser=browser
        ).sign_in(reconsent=reconsent)

    assert requests == [TOKEN_URL, JWKS_URL]
    assert authorize["response_type"] == ["code"]
    assert authorize["code_challenge_method"] == ["S256"]
    assert authorize["resource"] == [RESOURCE]
    assert PLAN_SCOPE in authorize["scope"][0].split()
    assert authorize["state"] != authorize["nonce"]
    return enabled, authorize


async def test_pkce_rfc7636_vector() -> None:
    assert pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == (
        "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )


async def test_first_and_returning_sign_in_use_correct_registration_and_scopes(
    tmp_path: Path, signing_key: tuple[rsa.RSAPrivateKey, dict[str, object]]
) -> None:
    directory = tmp_path / "profile"
    enabled, initial = await run_sign_in(directory, signing_key)
    path = directory / "profile.json"
    initial_record = json.loads(path.read_text())

    assert enabled
    assert initial["client_id"] == ["dynamic_agent_client"]
    assert initial["agent_name_hint"] == ["CrossCheck AI"]
    assert "id_token_hint" not in initial
    assert initial_record["client_id"] == _CLIENT
    assert initial_record["subject"] == _SUBJECT
    assert initial_record["tokens"]["refresh_token"] == "synthetic-refresh"
    assert (directory.stat().st_mode & 0o777) == 0o700
    assert (path.stat().st_mode & 0o777) == 0o600

    enabled, returning = await run_sign_in(directory, signing_key, reconsent=True)

    assert enabled
    assert returning["client_id"] == [_CLIENT]
    assert returning["ext_agent_host_id"] == initial["ext_agent_host_id"]
    assert returning["id_token_hint"] == [initial_record["tokens"]["id_token"]]
    assert returning["prompt"] == ["consent"]
    assert "agent_name_hint" not in returning
    for parameter in ("state", "nonce", "code_challenge"):
        assert returning[parameter] != initial[parameter]


async def test_returning_sign_in_for_different_subject_preserves_profile(
    tmp_path: Path, signing_key: tuple[rsa.RSAPrivateKey, dict[str, object]]
) -> None:
    directory = tmp_path / "profile"
    await run_sign_in(directory, signing_key)
    path = directory / "profile.json"
    before = path.read_bytes()

    with pytest.raises(AuthError, match="different_account_for_saved_client"):
        await run_sign_in(directory, signing_key, subject="synthetic-other-account")

    assert path.read_bytes() == before


async def test_missing_plan_scope_retains_identity_but_blocks_token_and_gpt_request(
    tmp_path: Path, signing_key: tuple[rsa.RSAPrivateKey, dict[str, object]]
) -> None:
    directory = tmp_path / "profile"
    enabled, _ = await run_sign_in(directory, signing_key, scope="openid profile")
    assert not enabled
    assert json.loads((directory / "profile.json").read_text())["subject"] == _SUBJECT

    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("Missing plan permission reached an HTTP endpoint")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        auth = ChatGPTAuth(client, LocalProfile(directory))
        with pytest.raises(AuthError, match="chatgpt_plan_scope_missing"):
            await auth.get_access_token()
        provider = GPTProvider(client, auth.get_access_token)
        result = await provider.execute(
            VerifiedJobInput(
                job_id="583faf86-fd28-4bd0-b258-89a7c50f3170",
                options=ProviderOptions(provider=Provider.GPT, model="gpt-6.1-sol"),
                question="Synthetic question",
                context="",
                timeout_seconds=10,
            )
        )
        assert result.outcome is ProviderErrorCode.AUTHENTICATION_FAILED


async def test_gpt_provider_uses_injected_access_token_without_reauthorization(
    tmp_path: Path,
) -> None:
    profile = await seed_profile(tmp_path / "profile", expires_at=time() + 3600)
    seen = []

    # 유효한 저장 토큰을 사용한 합성 Responses 호출만 허용.
    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.headers["Authorization"] == "Bearer synthetic-old-access"
        event = {
            "type": "response.completed",
            "response": {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": "Synthetic answer"}
                        ],
                    }
                ],
            },
        }
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=f"data: {json.dumps(event)}\n\n".encode(),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        auth = ChatGPTAuth(client, profile)
        result = await GPTProvider(client, auth.get_access_token).execute(
            VerifiedJobInput(
                job_id=uuid4(),
                options=ProviderOptions(provider=Provider.GPT, model="gpt-6.1-sol"),
                question="Synthetic question",
                context="",
                timeout_seconds=10,
            )
        )

    assert result.outcome == "b_complete"
    assert seen == ["https://api.openai.com/v1/responses"]


@pytest.mark.parametrize(
    ("params", "existing", "code"),
    [
        (
            {"state": "wrong", "error": "access_denied"},
            None,
            AuthErrorCode.INVALID_STATE,
        ),
        (
            {"state": "expected", "error": "access_denied"},
            None,
            AuthErrorCode.ACCESS_DENIED,
        ),
        (
            {"state": "expected", "code": "code", "client_id": "another"},
            _CLIENT,
            AuthErrorCode.CLIENT_MISMATCH,
        ),
        (
            {"state": "expected", "code": "code", "client_id": "dynamic_agent_client"},
            None,
            AuthErrorCode.INCOMPLETE_AUTHORIZATION,
        ),
        (
            {"state": "expected", "code": "code"},
            None,
            AuthErrorCode.INCOMPLETE_AUTHORIZATION,
        ),
        (
            {"state": "expected", "client_id": _CLIENT},
            None,
            AuthErrorCode.INCOMPLETE_AUTHORIZATION,
        ),
        (
            {"state": ["expected", "expected"], "code": "code"},
            _CLIENT,
            AuthErrorCode.INVALID_CALLBACK,
        ),
    ],
)
async def test_callback_rejects_invalid_state_denial_or_registration(
    params: dict[str, object],
    existing: str | None,
    code: AuthErrorCode,
) -> None:
    with pytest.raises(AuthError) as error:
        parse_callback(urlencode(params, doseq=True), "expected", existing)
    assert error.value.code is code


async def test_listener_ignores_wrong_state_and_valid_denial_never_exchanges_code(
    tmp_path: Path,
) -> None:
    async def browser(url: str) -> bool:
        params = parse_qs(urlsplit(url).query)
        redirect = params["redirect_uri"][0]
        invalid = await send_callback(
            redirect, {"state": "wrong", "code": "synthetic-code"}
        )
        assert invalid.status_code == 400
        await send_callback(
            redirect, {"state": params["state"][0], "error": "access_denied"}
        )
        return True

    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("Denied authorization attempted to exchange a code")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        auth = ChatGPTAuth(
            client, LocalProfile(tmp_path / "profile"), open_browser=browser
        )
        with pytest.raises(AuthError, match="access_denied"):
            await auth.sign_in(timeout=1)


async def test_callback_timeout_closes_listener(tmp_path: Path) -> None:
    callback = None

    # 브라우저는 열렸지만 콜백은 도착하지 않는 상황 재현.
    async def browser(url: str) -> bool:
        nonlocal callback
        callback = urlsplit(parse_qs(urlsplit(url).query)["redirect_uri"][0])
        return True

    # 시간 만료 후 토큰 교환 시도가 없는지 확인.
    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("Timed-out callback attempted to exchange credentials")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        auth = ChatGPTAuth(
            client, LocalProfile(tmp_path / "profile"), open_browser=browser
        )
        with pytest.raises(AuthError, match="callback_timeout"):
            await auth.sign_in(timeout=0.01)

    assert callback is not None
    with pytest.raises(OSError):
        await asyncio.open_connection(callback.hostname, callback.port)


@pytest.mark.parametrize(
    "overrides",
    [
        {"nonce": "other"},
        {"aud": "other"},
        {"aud": [_CLIENT, "other"], "azp": "other"},
        {"iss": "https://example.test"},
        {"exp": 0},
        {"exp": "4000000000"},
        {"sub": ""},
    ],
)
async def test_signed_id_token_claims_fail_closed(
    overrides: dict[str, object],
    signing_key: tuple[rsa.RSAPrivateKey, dict[str, object]],
    tmp_path: Path,
) -> None:
    private_key, public_key = signing_key

    def jwks(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == JWKS_URL
        return httpx.Response(200, json={"keys": [public_key]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(jwks)) as client:
        auth = ChatGPTAuth(client, LocalProfile(tmp_path / "profile"))
        with pytest.raises(AuthError, match="id_token_validation_failed"):
            await auth._verify_id_token(
                signed_token(private_key, **overrides), _CLIENT, "synthetic-nonce"
            )


@pytest.mark.parametrize(
    "mode",
    [
        "untrusted-signature",
        "duplicate-kid",
        "unknown-kid",
        "wrong-algorithm",
        "wrong-key-operations",
    ],
)
async def test_id_token_signature_algorithm_and_jwks_key_selection(
    mode: str,
    signing_key: tuple[rsa.RSAPrivateKey, dict[str, object]],
    tmp_path: Path,
) -> None:
    private_key, public_key = signing_key
    keys = [public_key]
    token = signed_token(private_key)
    if mode == "untrusted-signature":
        token = signed_token(
            rsa.generate_private_key(public_exponent=65537, key_size=2048)
        )
    elif mode == "duplicate-kid":
        keys = [public_key, {**public_key, "use": "enc"}]
    elif mode == "unknown-kid":
        keys = [{**public_key, "kid": "other"}]
    elif mode == "wrong-key-operations":
        keys = [{**public_key, "key_ops": ["sign"]}]
    else:
        token = jwt.encode(
            {"sub": _SUBJECT},
            b"synthetic-key-used-only-in-this-test",
            algorithm="HS256",
            headers={"kid": "synthetic-key"},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": keys})
        )
    ) as client:
        auth = ChatGPTAuth(client, LocalProfile(tmp_path / "profile"))
        with pytest.raises(AuthError, match="id_token_validation_failed"):
            await auth._verify_id_token(token, _CLIENT, "synthetic-nonce")


async def test_invalid_code_exchange_retains_registration_without_credentials(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile"

    async def browser(url: str) -> bool:
        params = parse_qs(urlsplit(url).query)
        await send_callback(
            params["redirect_uri"][0],
            {
                "state": params["state"][0],
                "code": "synthetic-code",
                "client_id": _CLIENT,
            },
        )
        return True

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(400, json={"error": "invalid_grant"})
        )
    ) as client:
        auth = ChatGPTAuth(client, LocalProfile(directory), open_browser=browser)
        with pytest.raises(AuthError, match="invalid_grant"):
            await auth.sign_in(timeout=1)

    record = json.loads((directory / "profile.json").read_text())
    assert record["client_id"] == _CLIENT
    assert record["subject"] is None
    assert record.get("tokens") is None


async def test_two_profile_instances_send_only_one_refresh_and_reuse_replacement(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile"
    first_profile = await seed_profile(directory)
    refresh_started = asyncio.Event()
    release_refresh = asyncio.Event()
    refresh_count = 0

    async def transport(request: httpx.Request) -> httpx.Response:
        nonlocal refresh_count
        refresh_count += 1
        assert str(request.url) == TOKEN_URL
        assert parse_qs(request.content.decode()) == {
            "grant_type": ["refresh_token"],
            "client_id": [_CLIENT],
            "refresh_token": ["synthetic-old-refresh"],
            "resource": [RESOURCE],
        }
        refresh_started.set()
        await release_refresh.wait()
        return httpx.Response(200, json=token_payload())

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        first = ChatGPTAuth(client, first_profile)
        second = ChatGPTAuth(client, LocalProfile(directory))
        async with asyncio.TaskGroup() as tasks:
            task_a = tasks.create_task(first.get_access_token())
            await asyncio.wait_for(refresh_started.wait(), timeout=1)
            task_b = tasks.create_task(second.get_access_token())
            try:
                await asyncio.sleep(0)
                assert not task_b.done()
            finally:
                release_refresh.set()

    assert task_a.result() == task_b.result() == "synthetic-access"
    assert refresh_count == 1
    record = json.loads((directory / "profile.json").read_text())
    assert record["tokens"]["refresh_token"] == "synthetic-refresh"
    assert record["tokens"]["id_token"] == "synthetic-retained-id"
    assert record["tokens"]["expires_at"] > time()


async def test_profile_lock_excludes_other_process(tmp_path: Path) -> None:
    directory = tmp_path / "profile"
    profile = await seed_profile(directory)
    script = """
import asyncio
import sys
from pathlib import Path
from app.auth import AuthError, AuthErrorCode, LocalProfile

async def run():
    try:
        async with LocalProfile(Path(sys.argv[1]), lock_timeout=0.1).locked():
            return 1
    except AuthError as error:
        return 0 if error.code is AuthErrorCode.PROFILE_BUSY else 2

sys.exit(asyncio.run(run()))
"""
    async with profile.locked():
        child = await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, str(directory)
        )
        try:
            assert await asyncio.wait_for(child.wait(), timeout=3) == 0
        finally:
            if child.returncode is None:
                child.terminate()
                await child.wait()

    async with LocalProfile(directory).locked() as session:
        assert await session.read() is not None


async def test_failed_atomic_replace_keeps_old_profile_and_removes_temp_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    directory = tmp_path / "profile"
    profile = await seed_profile(directory)
    path = directory / "profile.json"
    before = path.read_bytes()

    # 원자적 교체 직전 로컬 쓰기 오류 재현.
    def fail_replace(*args: object, **kwargs: object) -> None:
        raise OSError("Synthetic disk failure")

    monkeypatch.setattr(profile_module.os, "replace", fail_replace)
    async with profile.locked() as session:
        record = await session.read()
        assert record is not None
        with pytest.raises(AuthError, match="profile_io_failed"):
            await session.write(record)

    assert path.read_bytes() == before
    assert list(directory.glob(".profile-*.tmp")) == []


async def test_oauth_redirect_does_not_forward_refresh_token(tmp_path: Path) -> None:
    profile = await seed_profile(tmp_path / "profile")
    requests = []

    # 리디렉션 대상에는 합성 토큰도 전달하지 않는지 확인.
    def transport(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(
            307, headers={"Location": "https://example.test/redirect"}
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(transport), follow_redirects=True
    ) as client:
        with pytest.raises(AuthError, match="authentication_failed"):
            await ChatGPTAuth(client, profile).get_access_token()

    assert requests == [TOKEN_URL]


@pytest.mark.parametrize(
    ("status", "error", "expected", "clear_tokens"),
    [
        (400, "invalid_grant", AuthErrorCode.TOKEN_EXPIRED, True),
        (400, "refresh_token_reused", AuthErrorCode.TOKEN_EXPIRED, True),
        (401, "invalid_client", AuthErrorCode.INVALID_CLIENT, False),
        (503, "invalid_grant", AuthErrorCode.AUTH_UNAVAILABLE, False),
        (429, "unknown", AuthErrorCode.AUTH_UNAVAILABLE, False),
    ],
)
async def test_refresh_stops_on_terminal_errors_and_preserves_transient_credentials(
    status: int,
    error: str,
    expected: AuthErrorCode,
    clear_tokens: bool,
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile"
    profile = await seed_profile(directory)
    path = directory / "profile.json"
    before = path.read_bytes()
    calls = 0

    def transport(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            status,
            json={"error": error, "error_description": "private synthetic diagnostic"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        auth = ChatGPTAuth(client, profile)
        with pytest.raises(AuthError) as failure:
            await auth.get_access_token()
        assert failure.value.code is expected
        assert failure.value.status == status
        assert "private synthetic diagnostic" not in str(failure.value)
        if clear_tokens:
            assert json.loads(path.read_bytes())["client_id"] == _CLIENT
            assert json.loads(path.read_bytes()).get("tokens") is None
            with pytest.raises(AuthError, match="login_required"):
                await auth.get_access_token()
        else:
            assert path.read_bytes() == before
    assert calls == 1


@pytest.mark.parametrize(
    ("expires_in", "expected"), [(0, None), (10, "synthetic-old-access")]
)
async def test_profile_without_refresh_token_has_explicit_expiry(
    expires_in: float,
    expected: str | None,
    tmp_path: Path,
) -> None:
    profile = await seed_profile(
        tmp_path / "profile", refresh_token=None, expires_at=time() + expires_in
    )

    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("No refresh token was available")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        auth = ChatGPTAuth(client, profile)
        if expected is None:
            with pytest.raises(AuthError, match="token_expired"):
                await auth.get_access_token()
        else:
            assert await auth.get_access_token() == expected


async def test_refresh_rechecks_plan_grant_and_saves_rotated_credentials(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile"
    profile = await seed_profile(directory)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json=token_payload(scope="openid offline_access")
            )
        )
    ) as client:
        auth = ChatGPTAuth(client, profile)
        with pytest.raises(AuthError, match="chatgpt_plan_scope_missing"):
            await auth.get_access_token()

    record = json.loads((directory / "profile.json").read_text())
    assert record["tokens"]["refresh_token"] == "synthetic-refresh"
    assert PLAN_SCOPE not in record["tokens"]["scopes"]


class GatedTokenStream(httpx.AsyncByteStream):
    # 토큰 응답 읽기와 닫힘 시점 분리.
    def __init__(self) -> None:
        self.reading = asyncio.Event()
        self.release = asyncio.Event()
        self.closed = asyncio.Event()

    # 호출자 취소 후에도 회전 저장이 완료되는지 확인하기 위한 지연 응답.
    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.reading.set()
        await self.release.wait()
        yield json.dumps(token_payload()).encode()

    # 취소 전파 전 HTTP 응답 정리 확인.
    async def aclose(self) -> None:
        await asyncio.sleep(0)
        self.closed.set()


async def test_refresh_cancellation_waits_for_rotation_and_closes_response(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile"
    profile = await seed_profile(directory)
    stream = GatedTokenStream()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
    ) as client:
        auth = ChatGPTAuth(client, profile)
        async with asyncio.TaskGroup() as tasks:
            refresh = tasks.create_task(auth.get_access_token())
            try:
                await asyncio.wait_for(stream.reading.wait(), timeout=1)
                for _ in range(2):
                    assert refresh.cancel()
                    await asyncio.sleep(0)
                    assert not refresh.done()
                    assert not stream.closed.is_set()
            finally:
                stream.release.set()

        with pytest.raises(asyncio.CancelledError):
            refresh.result()
        assert stream.closed.is_set()
        assert await auth.get_access_token() == "synthetic-access"
    assert (
        json.loads((directory / "profile.json").read_text())["tokens"]["refresh_token"]
        == "synthetic-refresh"
    )


async def test_login_cancellation_closes_listener_and_idle_connection(
    tmp_path: Path,
) -> None:
    opened = asyncio.get_running_loop().create_future()

    async def browser(url: str) -> bool:
        callback = urlsplit(parse_qs(urlsplit(url).query)["redirect_uri"][0])
        reader, writer = await asyncio.open_connection(callback.hostname, callback.port)
        opened.set_result((callback, reader, writer))
        return True

    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("Cancelled login should not exchange credentials")

    profile = LocalProfile(tmp_path / "profile")
    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        auth = ChatGPTAuth(client, profile, open_browser=browser)
        writer = None
        try:
            async with asyncio.TaskGroup() as tasks:
                login = tasks.create_task(auth.sign_in(timeout=2))
                callback, reader, writer = await asyncio.wait_for(opened, timeout=1)
                assert login.cancel()
            with pytest.raises(asyncio.CancelledError):
                login.result()
            assert await asyncio.wait_for(reader.read(1), timeout=1) == b""
            with pytest.raises(OSError):
                await asyncio.open_connection(callback.hostname, callback.port)
        finally:
            if writer is not None:
                writer.close()
                await writer.wait_closed()
        with pytest.raises(AuthError, match="login_required"):
            await auth.get_access_token()


async def test_cancelled_code_exchange_closes_http_response_without_saving_tokens(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile"
    stream = GatedTokenStream()

    async def browser(url: str) -> bool:
        params = parse_qs(urlsplit(url).query)
        await send_callback(
            params["redirect_uri"][0],
            {
                "state": params["state"][0],
                "code": "synthetic-code",
                "client_id": _CLIENT,
            },
        )
        return True

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
    ) as client:
        auth = ChatGPTAuth(client, LocalProfile(directory), open_browser=browser)
        async with asyncio.TaskGroup() as tasks:
            task = tasks.create_task(auth.sign_in(timeout=2))
            await asyncio.wait_for(stream.reading.wait(), timeout=1)
            task.cancel()

        with pytest.raises(asyncio.CancelledError):
            task.result()
        assert stream.closed.is_set()
        with pytest.raises(AuthError, match="login_required"):
            await auth.get_access_token()


@pytest.mark.parametrize("mode", ["unsafe-mode", "symlink", "invalid-json", "hardlink"])
async def test_unsafe_or_corrupt_profile_fails_closed(
    mode: str,
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile"
    profile = await seed_profile(directory)
    path = directory / "profile.json"
    unrelated = tmp_path / "synthetic-other-profile"
    unrelated.write_text("synthetic external record", encoding="utf-8")
    unrelated.chmod(0o600)
    expected = AuthErrorCode.UNSAFE_PROFILE

    if mode == "unsafe-mode":
        path.chmod(0o644)
    elif mode == "symlink":
        path.unlink()
        path.symlink_to(unrelated)
    elif mode == "hardlink":
        os.link(path, directory / "second-link")
    else:
        path.write_text('{"invalid": "synthetic credential"}', encoding="utf-8")
        expected = AuthErrorCode.INVALID_PROFILE

    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("Unsafe credentials reached the network")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        with pytest.raises(AuthError) as failure:
            await ChatGPTAuth(client, profile).get_access_token()
        assert failure.value.code is expected
        assert "synthetic credential" not in str(failure.value)
    assert unrelated.read_text() == "synthetic external record"

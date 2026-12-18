import asyncio
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from urllib.parse import parse_qs

from app.auth.errors import AuthError, AuthErrorCode
from app.auth.profile import DYNAMIC_CLIENT, finish_before_cancellation, valid_token

CALLBACK_PATH = "/auth/callback"
LOOPBACK = "127.0.0.1"


@dataclass(frozen=True)
class Callback:
    code: str = field(repr=False)
    client_id: str


# 콜백을 현재 state에 묶고 최초 발급 또는 기존 클라이언트 ID 확인.
def parse_callback(query: str, state: str, existing_client: str | None) -> Callback:
    try:
        fields = parse_qs(
            query, keep_blank_values=True, max_num_fields=32, errors="strict"
        )
    except ValueError:
        raise AuthError(AuthErrorCode.INVALID_CALLBACK) from None
    if any(len(values) != 1 for values in fields.values()):
        raise AuthError(AuthErrorCode.INVALID_CALLBACK)
    params = {key: values[0] for key, values in fields.items()}
    if not secrets.compare_digest(params.get("state", "").encode(), state.encode()):
        raise AuthError(AuthErrorCode.INVALID_STATE)
    if "error" in params:
        code = (
            AuthErrorCode.ACCESS_DENIED
            if params["error"] == "access_denied"
            else AuthErrorCode.AUTH_FAILED
        )
        raise AuthError(code)

    returned_client = params.get("client_id")
    if (
        existing_client
        and returned_client is not None
        and returned_client != existing_client
    ):
        raise AuthError(AuthErrorCode.CLIENT_MISMATCH)
    client = existing_client or returned_client
    code = params.get("code")
    if not valid_token(client) or client == DYNAMIC_CLIENT or not valid_token(code):
        raise AuthError(AuthErrorCode.INCOMPLETE_AUTHORIZATION)
    return Callback(code=code, client_id=client)


# 단일 GET 요청의 Host와 경로를 확인해 콜백 쿼리만 반환.
def _callback_query(header: bytes, host: str) -> str | None:
    request, *headers = header.decode("ascii").split("\r\n")
    method, target, version = request.split()
    hosts = [
        value.strip()
        for line in headers
        for key, _, value in (line.partition(":"),)
        if key.lower() == "host"
    ]
    path, _, query = target.partition("?")
    if (
        method != "GET"
        or path != CALLBACK_PATH
        or version not in ("HTTP/1.0", "HTTP/1.1")
        or hosts != [host]
    ):
        return None
    return query


# 콜백 URL과 토큰 값이 노출되지 않는 고정 브라우저 응답.
def _write_response(writer: asyncio.StreamWriter, status: str) -> None:
    body = b"You can close this page and return to CrossCheck AI."
    writer.write(
        f"HTTP/1.1 {status}\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "Cache-Control: no-store\r\n"
        "Referrer-Policy: no-referrer\r\n"
        "Connection: close\r\n\r\n".encode("ascii")
        + body
    )


# 임시 루프백 서버를 먼저 열고, 완료·타임아웃·취소 시 소켓과 핸들러 정리.
@asynccontextmanager
async def listen_for_callback(
    state: str,
    existing_client: str | None,
) -> AsyncIterator[tuple[str, asyncio.Future[Callback | AuthError]]]:
    result = asyncio.get_running_loop().create_future()
    writers: set[asyncio.StreamWriter] = set()
    handlers: set[asyncio.Task[None]] = set()

    # 잘못된 요청은 거절하고 유효한 로그인 시도는 계속 대기.
    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        outcome: Callback | AuthError | None = None
        try:
            async with asyncio.timeout(3):
                header = await reader.readuntil(b"\r\n\r\n")
                try:
                    query = _callback_query(header, host)
                    if query is not None:
                        outcome = parse_callback(query, state, existing_client)
                    status = "200 OK" if outcome is not None else "404 Not Found"
                except AuthError as error:
                    if error.code not in {
                        AuthErrorCode.INVALID_STATE,
                        AuthErrorCode.INVALID_CALLBACK,
                    }:
                        outcome = error
                    status = "400 Bad Request"
                except ValueError:
                    status = "400 Bad Request"
                _write_response(writer, status)
                await writer.drain()
        except (
            OSError,
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            pass
        finally:
            writer.close()
            if outcome is not None and not result.done():
                result.set_result(outcome)
            with suppress(OSError):
                await writer.wait_closed()
            writers.discard(writer)

    # 활성 연결과 핸들러를 추적해 서버 종료 시 함께 정리.
    def connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writers.add(writer)
        task = asyncio.create_task(handle(reader, writer))
        handlers.add(task)
        task.add_done_callback(handlers.discard)

    try:
        server = await asyncio.start_server(
            connected, LOOPBACK, 0, limit=8192, start_serving=False
        )
    except OSError:
        raise AuthError(AuthErrorCode.CALLBACK_UNAVAILABLE) from None

    # 리스너를 닫고 이미 접속한 연결까지 종료 확인.
    async def close_server() -> None:
        server.close()
        for writer in writers:
            writer.close()
        await asyncio.gather(
            *(writer.wait_closed() for writer in writers), return_exceptions=True
        )
        await asyncio.gather(*handlers, return_exceptions=True)
        await server.wait_closed()

    try:
        port = server.sockets[0].getsockname()[1]
        host = f"{LOOPBACK}:{port}"
        try:
            await server.start_serving()
        except OSError:
            raise AuthError(AuthErrorCode.CALLBACK_UNAVAILABLE) from None
        yield f"http://{host}{CALLBACK_PATH}", result
    finally:
        result.cancel()
        await finish_before_cancellation(close_server())

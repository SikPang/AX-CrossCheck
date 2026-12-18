import asyncio
import errno
import fcntl
import json
import os
import stat
from collections.abc import AsyncIterator, Coroutine
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import Any, Self, TypeGuard
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    SecretStr,
    ValidationError,
    model_validator,
)

from app.auth.errors import AuthError, AuthErrorCode

DYNAMIC_CLIENT = "dynamic_agent_client"
_PROFILE_FILE = "profile.json"
_MAX_PROFILE_BYTES = 64 * 1024
_CONFIG = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


# HTTP 헤더와 폼에 사용할 토큰 문자열의 공백·제어 문자 검증.
def valid_token(value: object) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and bool(value)
        and value.isascii()
        and value.isprintable()
        and not any(character.isspace() for character in value)
    )


class TokenSet(BaseModel):
    model_config = _CONFIG

    access_token: SecretStr
    refresh_token: SecretStr | None = None
    id_token: SecretStr
    scopes: frozenset[str]
    expires_at: FiniteFloat = Field(ge=0)

    # 새 토큰과 디스크에서 복원한 토큰에 같은 검증 적용.
    @model_validator(mode="after")
    def validate_tokens(self) -> Self:
        values = (self.access_token, self.refresh_token, self.id_token)
        if any(
            value is not None and not valid_token(value.get_secret_value())
            for value in values
        ):
            raise ValueError("Invalid token")
        return self


class ProfileRecord(BaseModel):
    model_config = _CONFIG

    host_id: UUID = Field(default_factory=uuid4)
    client_id: str | None = None
    subject: str | None = Field(default=None, repr=False)
    tokens: TokenSet | None = None

    # 등록 ID와 검증된 계정에 연결된 토큰만 저장.
    @model_validator(mode="after")
    def validate_registration(self) -> Self:
        if self.client_id is not None and (
            not valid_token(self.client_id) or self.client_id == DYNAMIC_CLIENT
        ):
            raise ValueError("Invalid registered client")
        if self.subject is not None and (
            not self.subject.strip() or not self.client_id
        ):
            raise ValueError("Invalid account identity")
        if self.tokens is not None and not self.subject:
            raise ValueError("Missing account identity for credentials")
        return self


# 회전 토큰 갱신이나 파일 쓰기가 끝난 뒤 호출자 취소 전파.
async def finish_before_cancellation[T](operation: Coroutine[Any, Any, T]) -> T:
    task = asyncio.create_task(operation)
    interrupted: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError as error:
            interrupted = error
    if interrupted is not None:
        if not task.cancelled():
            task.exception()
        raise interrupted
    return task.result()


# 열린 디렉터리·파일의 소유자, 접근 모드, 종류와 하드링크 검증.
def _check_private(fd: int, *, directory: bool = False) -> None:
    info = os.fstat(fd)
    mode = 0o700 if directory else 0o600
    kind_ok = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if not kind_ok or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != mode:
        raise AuthError(AuthErrorCode.UNSAFE_PROFILE)


class _ProfileSession:
    # 잠금으로 보호되는 디렉터리 핸들 공유.
    def __init__(self, directory_fd: int) -> None:
        self._directory_fd = directory_fd

    # 소유자 전용 파일을 열어 크기 및 저장 레코드 검사.
    def _read(self) -> ProfileRecord | None:
        try:
            fd = os.open(
                _PROFILE_FILE,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=self._directory_fd,
            )
        except FileNotFoundError:
            return None
        except OSError as error:
            raise _storage_error(error) from None

        try:
            with os.fdopen(fd, "rb") as file:
                _check_private(file.fileno())
                raw = file.read(_MAX_PROFILE_BYTES + 1)
            if len(raw) > _MAX_PROFILE_BYTES:
                raise AuthError(AuthErrorCode.INVALID_PROFILE)
            return ProfileRecord.model_validate_json(raw)
        except ValidationError:
            raise AuthError(AuthErrorCode.INVALID_PROFILE) from None
        except OSError as error:
            raise _storage_error(error) from None

    # 디스크 읽기가 끝날 때까지 열린 디렉터리와 잠금 유지.
    async def read(self) -> ProfileRecord | None:
        return await finish_before_cancellation(asyncio.to_thread(self._read))

    # 검증된 레코드를 소유자 전용 임시 파일로 쓰고 원자적으로 교체.
    def _write(self, profile: ProfileRecord) -> None:
        data = profile.model_dump(mode="json", exclude={"tokens"})
        if profile.tokens is not None:
            tokens = profile.tokens
            data["tokens"] = {
                "access_token": tokens.access_token.get_secret_value(),
                "refresh_token": tokens.refresh_token.get_secret_value()
                if tokens.refresh_token is not None
                else None,
                "id_token": tokens.id_token.get_secret_value(),
                "scopes": sorted(tokens.scopes),
                "expires_at": tokens.expires_at,
            }

        directory = self._directory_fd
        temporary = f".profile-{uuid4().hex}.tmp"
        created = False
        try:
            fd = os.open(
                temporary,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory,
            )
            created = True
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(data, file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(
                temporary, _PROFILE_FILE, src_dir_fd=directory, dst_dir_fd=directory
            )
            created = False
            os.fsync(directory)
        except OSError as error:
            raise _storage_error(error) from None
        finally:
            if created:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass
                except OSError as error:
                    raise _storage_error(error) from None

    # 교체 파일이 기록될 때까지 파일 잠금 유지.
    async def write(self, profile: ProfileRecord) -> None:
        await finish_before_cancellation(asyncio.to_thread(self._write, profile))


# 원본 경로와 OS 상세 정보 대신 안전한 오류 코드 선택.
def _storage_error(error: OSError) -> AuthError:
    unsafe = {errno.ELOOP, errno.ENOTDIR}
    return AuthError(
        AuthErrorCode.UNSAFE_PROFILE
        if error.errno in unsafe
        else AuthErrorCode.PROFILE_IO
    )


class LocalProfile:
    # PoC와 분리된 정식 로컬 프로필 경로 설정.
    def __init__(
        self, directory: Path | None = None, *, lock_timeout: float = 10
    ) -> None:
        self.directory = (
            directory
            if directory is not None
            else Path.home() / ".config/crosscheck-ai/siwc"
        )
        self._lock_timeout = lock_timeout

    # 경로를 열고 소유권·모드를 확인한 파일 디스크립터만 잠금에 사용.
    def _open_profile(self, resources: ExitStack) -> tuple[int, int]:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory_fd = os.open(
            self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        resources.callback(os.close, directory_fd)
        _check_private(directory_fd, directory=True)

        lock_fd = os.open(
            ".lock",
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
            dir_fd=directory_fd,
        )
        resources.callback(os.close, lock_fd)
        _check_private(lock_fd)
        return directory_fd, lock_fd

    # 같은 프로필의 파일 읽기·갱신·저장을 프로세스 간 잠금으로 직렬화.
    @asynccontextmanager
    async def locked(self) -> AsyncIterator[_ProfileSession]:
        with ExitStack() as resources:
            try:
                directory_fd, lock_fd = await finish_before_cancellation(
                    asyncio.to_thread(self._open_profile, resources)
                )
                async with asyncio.timeout(self._lock_timeout):
                    while True:
                        try:
                            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            await asyncio.sleep(0.025)
                        else:
                            break
            except TimeoutError:
                raise AuthError(AuthErrorCode.PROFILE_BUSY) from None
            except OSError as error:
                raise _storage_error(error) from None
            yield _ProfileSession(directory_fd)

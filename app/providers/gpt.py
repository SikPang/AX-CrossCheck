import json
import httpx
from collections.abc import AsyncIterable, AsyncIterator
from app.domain.models import ProviderResult, TokenUsage, VerifiedJobInput, WebEvidence, WebSource, WebToolEvent
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from time import perf_counter
from app.domain.enums import ProviderErrorCode

class GPTProvider:
    def __init__(self, client: httpx.AsyncClient, get_access_token: Callable[[], Awaitable[str]]):
        self._client = client
        self._get_access_token = get_access_token

    async def execute(self, job: VerifiedJobInput) -> ProviderResult:
        started = perf_counter()

        try:
            token = await self._get_access_token()

            if not token or not token.strip():
                return self._failure(job, ProviderErrorCode.AUTHENTICATION_FAILED, started)

            async with aclosing(stream_events(self._client, job, token)) as events:
                response = await collect_completed_response(events)

            return build_result(job, response, perf_counter() - started)

        except httpx.HTTPStatusError as error:
            return self._failure(job, map_http_error(error.response.status_code), started)

        except httpx.TimeoutException:
            return self._failure(job, ProviderErrorCode.TIMEOUT, started)

        except httpx.RequestError:
            return self._failure(job, ProviderErrorCode.MODEL_CALL_FAILED, started)

        except (ValueError, TypeError):
            return self._failure(job, ProviderErrorCode.INCOMPLETE_RESPONSE, started)

    @staticmethod
    def _failure(job: VerifiedJobInput, code: ProviderErrorCode, started: float) -> ProviderResult:
        return ProviderResult(
            outcome=code,
            error_code=code,
            requested_model=job.options.model,
            requested_effort=job.options.reasoning_effort,
            duration_seconds=perf_counter() - started,
        )

def build_payload(job: VerifiedJobInput) -> dict[str, object]:
    payload = {
        "model": job.options.model,
        "input": [{"role": "user", "content": job.question}],
        "reasoning": {"effort": job.options.reasoning_effort.value},
        "stream": True,
        "store": False,
        "instructions": (
            "Answer independently. State uncertainty. "
            "If web search is enabled, use authoritative sources and cite them."
        ),
    }

    if job.options.web_search:
        payload["tools"] = [{"type": "web_search"}]
        payload["include"] = ["web_search_call.action.sources"]

    return payload

async def iter_sse_events(lines: AsyncIterable[str]) -> AsyncIterator[dict[str, object]]:
    data: list[str] = []

    async for line in lines:
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
            continue

        if line or not data:
            continue

        payload = "\n".join(data)
        data.clear()

        if payload == "[DONE]":
            return

        event = json.loads(payload)

        if not isinstance(event, dict):
            raise ValueError("Invalid SSE event")

        yield event

    if data:
        raise ValueError("Incomplete SSE event")

# OpenAI에 질문을 보내고 생성 중인 응답을 받음
async def stream_events(client: httpx.AsyncClient, job: VerifiedJobInput, access_token: str) -> AsyncIterator[dict[str, object]]:
    async with client.stream(
        "POST",
        "https://api.openai.com/v1/responses",
        headers={"Authorization": f"Bearer {access_token}"},
        json=build_payload(job),
        follow_redirects=False,
        timeout=httpx.Timeout(10.0, read=None),
    ) as response:
        response.raise_for_status()

        content_type = response.headers.get("content-type", "")

        if content_type.split(";")[0].strip().lower() != "text/event-stream":
            raise ValueError("Expected SSE response")

        response.encoding = "utf-8"

        async for event in iter_sse_events(response.aiter_lines()):
            yield event

# SSE 이벤트를 순차적으로 확인하다가 전체 응답 생성이 완료되면 최종 응답 데이터를 반환
# OpenAI 공식 문서에서도 response.completed를 수신하기 전까지 스트리밍 텍스트를 확정된 결과로 취급하지 않도록 안내
async def collect_completed_response(events: AsyncIterable[dict[str, object]]) -> dict[str, object]:
    async for event in events:
        kind = event.get("type")

        if kind == "response.completed":
            response = event.get("response")

            if isinstance(response, dict) and response.get("status") == "completed":
                return response

            raise ValueError("Invalid completed response")

        if kind in {"response.failed", "response.incomplete", "error"}:
            raise ValueError("GPT response failed")

    raise ValueError("Stream ended without completion")

# 최종 응답 JSON에서 AI가 생성한 답변 텍스트만 추출
# OpenAI의 output에는 답변 텍스트뿐 아니라 추론 및 웹 도구 실행 정보도 포함될 수 있어서 메시지의 output_text만 추출
def extract_answer(response: dict[str, object]) -> str:
    output = response.get("output")

    if not isinstance(output, list):
        raise ValueError("Invalid response output")

    parts: list[str] = []

    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue

        for content in item.get("content", []):
            if isinstance(content, dict) and content.get("type") == "output_text":
                text = content.get("text")

                if not isinstance(text, str):
                    raise ValueError("Invalid output text")

                parts.append(text)

    answer = "\n".join(parts)

    if not answer.strip():
        raise ValueError("Empty answer")

    return answer

# OpenAI의 응답 형식을 기존 Orchestrator가 사용하는 공통 결과 모델로 변환
def build_result(job: VerifiedJobInput, response: dict[str, object], duration_seconds: float) -> ProviderResult:
    reasoning = response.get("reasoning")
    usage = response.get("usage")

    token_usage = None

    if isinstance(usage, dict):
        token_usage = TokenUsage(
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            total_tokens=usage.get("total_tokens"),
        )

    return ProviderResult(
        outcome="b_complete",
        answer=extract_answer(response),
        requested_model=job.options.model,
        reported_model=response.get("model"),
        requested_effort=job.options.reasoning_effort,
        reported_effort=reasoning.get("effort") if isinstance(reasoning, dict) else None,
        duration_seconds=duration_seconds,
        token_usage=token_usage,
        evidence=extract_web_evidence(response)
    )

# OpenAI가 반환한 출처 목록을 내부 WebSource 객체 목록으로 변환
def extract_sources(rows: object, source_type: str) -> list[WebSource]:
    sources: list[WebSource] = []

    if not isinstance(rows, list):
        return sources

    for row in rows:
        if not isinstance(row, dict):
            continue

        if source_type == "citation" and row.get("type") != "url_citation":
            continue

        url = row.get("url")
        title = row.get("title")

        if isinstance(url, str) and url.strip():
            sources.append(WebSource(
                url=url,
                title=title if isinstance(title, str) else None,
                source_type=source_type,
            ))

    return sources

# API 응답 전체에서 웹 도구 실행 기록과 출처를 찾아 하나의 WebEvidence로 합침
def extract_web_evidence(response: dict[str, object]) -> WebEvidence:
    events: list[WebToolEvent] = []
    sources: list[WebSource] = []

    action_names = {
        "search": "web_search",
        "open_page": "web_fetch",
        "find_in_page": "find_in_page",
    }

    for item in response.get("output", []):
        if not isinstance(item, dict):
            continue

        if item.get("type") == "web_search_call":
            action = item.get("action")

            if not isinstance(action, dict):
                action = {}

            tool_name = action_names.get(action.get("type"), "unknown_web_tool")
            status = item.get("status", "unknown")
            target_url = action.get("url")

            events.append(WebToolEvent(
                tool_name=tool_name,
                status=status,
                target_url=target_url,
            ))

            if status == "completed":
                sources.extend(extract_sources(action.get("sources"), "search_result"))

                if isinstance(target_url, str) and target_url.strip():
                    sources.append(WebSource(url=target_url, source_type="page_target"))

        elif item.get("type") == "message":
            for content in item.get("content", []):
                if isinstance(content, dict):
                    sources.extend(extract_sources(content.get("annotations"), "citation"))

    return WebEvidence(
        tool_events=tuple(events),
        sources=tuple(sources),
        search_performed=True if any(
            e.tool_name == "web_search" and e.status == "completed"
            for e in events
        ) else None,
        page_fetch_performed=True if any(
            e.tool_name == "web_fetch" and e.status == "completed"
            for e in events
        ) else None,
    )

 #OpenAI가 반환한 HTTP 상태 코드를 프로젝트의 공통 오류 코드로 변환
def map_http_error(status: int) -> ProviderErrorCode:
    errors = {
        401: ProviderErrorCode.AUTHENTICATION_FAILED,
        403: ProviderErrorCode.AUTHENTICATION_FAILED,
        402: ProviderErrorCode.BILLING_BLOCKED,
        429: ProviderErrorCode.USAGE_LIMIT,
        408: ProviderErrorCode.TIMEOUT,
        504: ProviderErrorCode.TIMEOUT,
    }

    return errors.get(status, ProviderErrorCode.MODEL_CALL_FAILED)
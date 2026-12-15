# PoC 2.2 · 구독 모델 웹 검색과 원문 조회

## 실행

기존 구독 프로필로 실행해요. 계정에서 추가 크레딧이 꺼져 있음을 확인한 뒤 해당 플래그를 지정해요.

```sh
uv run --script poc/siwc_probe.py run --model gpt-6.1-sol --plan-credits-disabled --effort low --web --web-case latest
uv run --script poc/claude_probe.py run --usage-credits-disabled --model sonnet --effort low --web --web-case latest --timeout 60
```

[공개 검증 질문](web_cases.py)은 `latest`, `page`, `compare`, `control` 중 하나를 선택해요. `--web`만 지정하면 `latest`예요. 앞으로 Claude 실호출 검증은 필요한 시나리오를 낮은 강도로 한 번씩 실행하고, 응답 처리와 오류 조건은 네트워크 없는 테스트로 확인하는 것을 기본으로 해요.

## 실행 흐름

- [GPT `request_answer()`](siwc_probe.py)는 구독 OAuth로 공식 Responses API에 `web_search`, `include=["web_search_call.action.sources"]`, `stream: true`, `store: false`를 보내요. `read_answer()`는 검색 SSE와 `web_search_call` item을 호출 ID로 합치고, `search`와 `open_page` 상태를 읽어요. 응답의 `url_citation`은 답변 인용으로, `action.sources`는 도구가 참조한 자료로 기록해요. 일반 종량제 API도 이 형태를 문서화하고, OAuth에서는 실제 가용성이 모델 및 계정 정책에 따라 달라져요. [Responses 웹 검색](https://developers.openai.com/api/docs/guides/tools-web-search) · [Responses SSE](https://developers.openai.com/api/reference/resources/responses/streaming-events) · [구독 프리뷰 제약](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)
- [Claude `one_turn_options()`](claude_probe.py)는 새 세션에 `tools=["WebSearch", "WebFetch"]`를 등록해요. `dontAsk`와 Python 공식 도메인으로 한정된 WebFetch 허용 규칙, 빈 MCP 설정, 기존 작업 폴더·설정 격리를 적용해요. 초기화에서 노출된 도구가 정확히 두 개이고 MCP·스킬이 비어 있는지 확인해요. `collect_answer()`는 `AssistantMessage.ToolUseBlock.id`와 `UserMessage.ToolResultBlock.tool_use_id`를 연결해요. `web_result()`는 SDK의 `tool_use_result`에서 검색 결과 링크를 읽고, 조회는 HTTP 2xx와 조회 URL 및 결과 본문을 확인해요. 답변의 Markdown 링크는 별도로 읽어요. Agent SDK 0.2.192와 런타임 2.1.345의 Claude Pro 로그인에서 확인했어요. 일반 종량제 Messages API에는 별도 버전의 서버 도구가 있어 이 SDK의 타입과 호출 형식이 달라요. [Python SDK 도구 타입](https://code.claude.com/docs/en/agent-sdk/python#webfetch) · [Claude 권한](https://code.claude.com/docs/en/agent-sdk/permissions) · [구독 사용](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) · [Messages API 웹 검색](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool)
- [`web_check()`](web_cases.py)는 검색, 지정한 URL 열기, 두 번의 검색, 호출 0회에 해당하는 증거를 확인해요. 답변에 링크만 있거나 도구가 실패하면 실행 증거가 부족하다고 반환해요. SSE 중단·HTTP 오류와 SDK 종료 오류·타임아웃도 실패로 반환해요. 질문은 공개 고정 문장이고, 페이지의 지시문은 무시하도록 모델에 지시해요. PoC는 도구가 보고한 출처와 실행 증거를 기록하고, 주장의 근거 여부는 공식 페이지와 직접 대조했어요.

## 2026-12-12 실호출

| 시나리오 | GPT 6.1 Sol | Claude Sonnet 5.5 |
| --- | --- | --- |
| 최신 정보 | 검색 1회, 페이지 열기 1회 · 8.20초 | 검색 1회 · 8.17초 |
| 지정 URL | 페이지 열기 1회 · 6.52초 | WebFetch 1회 · 5.13초 |
| 공식 자료 비교 | 검색 2회 · 11.30초 | 검색 2회 · 11.45초 |
| 검색 불필요 | 0회 · 2.51초 | 0회 · 2.13초 |

두 모델 모두 Python 3.15.3과 2026년 12월 8일을 답했고, 공식 릴리스 페이지와 일치했어요. 지정 URL의 `asyncio.run()`은 같은 스레드에서 다른 이벤트 루프가 실행 중이면 사용할 수 없다는 답도 문서와 일치했어요. 비교 답변에서 PEP 810의 명시적 지연 가져오기와 PEP 814의 불변 `frozendict`를 각 PEP 본문에서 확인했어요. Claude가 언급한 시작 시간·메모리 절감은 코드와 사용 패턴에 따라 달라져요. 도구를 켠 상태의 `2 + 2`에는 둘 다 `4`를 답했어요. [Python 3.15.3 릴리스](https://www.python.org/downloads/release/python-3153/) · [asyncio Runners](https://docs.python.org/3/library/asyncio-runner.html) · [PEP 810](https://peps.python.org/pep-0810/) · [PEP 814](https://peps.python.org/pep-0814/)

Claude 최신 정보의 첫 실행은 초기화에서 플러그인 메타데이터가 비어 있어야 한다는 조건 때문에 종료됐어요. 실제 격리 조건인 도구·MCP·스킬을 검사하도록 바로잡았어요. 다음 실행은 WebFetch만 사용해 검색 판정을 통과하지 못했고, WebSearch를 먼저 쓰도록 명시한 재시도에서 통과했어요. 다른 Claude 시나리오는 각 한 번 실행했어요.

GPT의 `open_page`에서는 열기 이벤트와 대상 URL을, Claude의 WebFetch에서는 HTTP 성공과 처리된 결과를 확인했어요. 전체 HTML과 공급자 내부의 조회·캐시 동작은 확인 범위 밖이에요. 계정 화면의 개별 호출 차감, 다른 모델과 계정의 동작, 구독에서의 도구별 제한은 확인하지 못했어요.

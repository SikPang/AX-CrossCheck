# PoC 4.2 · ChatGPT Sites MCP

## PoC 4.2.1 실행 결과

개인 계정의 **CrossCheck Sites MCP PoC**를 소유자 한 명만 접근하는 상태로 배포했어요. [배포된 Site](https://crosscheck-sites-mcp-poc.royalelm256.chatgpt.site)

| 확인 항목 | 결과 |
| --- | --- |
| Worker 구현 | `ping`은 `pong`을, `echo`는 입력을 반환해요. 둘 다 서버가 생성한 UUID와 UTC 실행 시각을 포함해요. |
| 로컬 테스트 | 3개 통과. 두 프로토콜의 탐색 응답, 한국어·이모지 보존, 실행 ID·시각과 서버 로그 일치, 잘못된 입력이 실행으로 기록되지 않는지 검증했어요. |
| 비공개 배포 | Sites가 배포 `succeeded`와 `has_mcp=true`를 보고했어요. 라이브 사이트 루트도 HTTP 200을 반환했어요. |
| 플러그인 생성 및 설치 | Sites가 관리형 MCP 연결을 반환했고 플러그인 관리 도구가 `already_installed`를 확인했어요. |
| 운영 로그 | 일반 Chat이 반환한 `ping`·`echo` 실행 ID와 UTC 시각이 각각 운영 Worker 로그의 `crosscheck_mcp_executed` 이벤트와 일치했어요. |
| 일반 Chat 직접 호출 | **`ping`과 `echo` 각각 1회 검증**했어요. 일반 Chat의 반환 원본과 운영 로그를 함께 대조했어요. |

Site 전용 서비스 인증으로 소유자 전용 Site의 루트는 열렸어요. 같은 방법으로 `/mcp`의 탐색을 요청하면 OAuth 리소스 메타데이터가 포함된 HTTP 401 Bearer 응답이 돌아왔어요. Site의 일반 HTTP 접근 인증과 관리형 MCP 연결 인증이 구분된다는 점을 확인했어요. GPT·Claude 추론 또는 토큰은 이 배포와 점검에 사용하지 않았어요.

### 코드와 검증 기준

- [Worker](sites-mcp/worker/index.js)가 `POST /mcp`에서 도구를 제공해요. `tools/call` 성공 시에만 `crosscheck_mcp_executed`, 도구명, 실행 ID, 실행 시각을 Workers 로그에 남겨요. 입력 문자열·계정 정보·토큰은 로그에 남기지 않아요.
- [배포 설정](sites-mcp/.openai/hosting.json)이 Site의 MCP 기능을 선언하고, [빌드](sites-mcp/build.mjs)가 이를 Worker ES module과 함께 배치해요. 기존 Desktop 플러그인과 로컬 Provider 코드는 유지했어요.
- 일반 Chat에 나타난 **Sites 플러그인의 네이티브 도구 호출 상세**와 운영 Worker 로그에서 `ping`·`echo` 각각의 실행 ID 및 시각이 맞아야 통과예요. 플러그인 첨부, 텍스트 답변, 명령 실행 표시 및 연결 탐색만으로는 통과하지 않아요. [공식 연결 절차](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites) · [MCP Tool Calling](https://modelcontextprotocol.io/specification/latest/server/tools)

### 일반 Chat 재현 절차

같은 Plus 계정의 **Plugins → Personal → Created by you → CrossCheck Sites MCP PoC**를 열어요. 이미 설치되어 있어 `Connect`가 표시될 때만 계정 연결을 진행해요. 새 **Chat**에서 제목에 `Sites`가 있는 플러그인을 첨부해요. [Sites 플러그인 설치·사용](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites)

```text
CrossCheck Sites MCP PoC 플러그인에 노출된 MCP 도구를 직접 호출해 줘.
먼저 ping을 한 번 호출해 줘. 그다음 echo를 한 번 호출하면서 message에
‘CrossCheck 4.2.1 · 한글 검증 42’를 넣어 줘.
두 도구의 실제 value, execution_id, executed_at을 도구 결과에서 읽어 각각 그대로 보여 줘.
도구를 호출할 수 없으면 그 사실만 알려 줘. Shell, 파일 읽기, 별도 HTTP 요청으로 대신하지 마.
```

## PoC 4.2.2 공식 지원 범위 조사

| 항목 | 확인 범위 |
| --- | --- |
| 외부 네트워크 | Sites의 Cloudflare Worker에서 HTTP(S) 외부 연결이 가능해요. Mac의 `127.0.0.1`은 클라우드에서 바로 접근하는 주소가 아니에요. 실제 외부 대상의 도달성과 인증은 별도로 검증해야 해요. [Worker Fetch](https://developers.cloudflare.com/workers/runtime-apis/fetch/) |
| 인증된 HTTPS | Site가 MCP 호출자의 Site 접근 권한을 확인해요. Mac과의 요청 교환에는 해당 경로를 위한 별도 서비스 인증과 요청 소유권 검증이 필요해요. Site HTTP 서비스 인증이 관리형 `/mcp`의 OAuth 대신 동작하지 않음을 이번에 확인했어요. [Site 연결과 권한](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites) |
| Mac Worker의 아웃바운드 연결 | 비공개 Site의 HTTPS API와 D1에 짧게 보존되는 작업 큐를 두고, Mac이 능동적으로 작업을 가져와 결과를 게시하는 형태를 검토할 수 있어요. Sites에 Mac Worker용 내장 큐가 확인된 것은 아니고, Worker가 읽을 수 있는 Site 접근과 재시도·중복 처리·만료 정책이 별도로 필요해요. Secure MCP Tunnel은 아웃바운드 Polling을 제공하지만, Platform 런타임 Key 및 Custom MCP 등록 권한을 요구하는 별도 경로예요. [Sites 사용량과 저장소](https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites) · [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) |
| MCP 실행 기한 | Sites가 일반 Chat의 MCP 응답을 기다리는 공식 고정 시간을 확인하지 못했어요. Cloudflare Worker 제한과 Secure MCP Tunnel의 120초 제한은 해당 경로의 별도 제한이에요. 비동기 작업 ID만 즉시 반환하는 방식은 같은 턴에 B의 최종 결과까지 받는다는 보장을 주지 않아요. [Worker 제한](https://developers.cloudflare.com/workers/platform/limits/) · [Tunnel 제한](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels#limits) |
| 비용과 구독 | Plus의 Sites 호스팅은 현재 구독에 포함되고 작성·편집에는 Codex 사용량이 적용돼요. 독립 중계 서비스의 비용과 사용량은 설계에 따라 달라져요. GPT·Claude 자격 증명은 Mac에 유지하는 경계로 검토했어요. GPT 구독 호출은 해당 사용자 요청, 로컬 또는 사용자 전용 런타임, 승인한 연결 앱과 사용량 조건을 따라야 해요. Claude는 기존 구독 로그인 SDK 경로를 유지해요. [Sites 비용](https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites) · [OpenAI 구독 인증 약관](https://openai.com/policies/sign-in-with-chatgpt-terms/) · [Claude 구독과 Agent SDK](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) |

## PoC 4.2.2 실행 절차

일반 Chat의 `local_worker_echo` 도구는 [Sites Worker](sites-mcp/worker/jobs.js)에서 D1 작업을 생성해요. [Mac의 Python Worker](sites-mcp/local_worker.py)가 HTTPS로 수령한 뒤 지정된 시간만큼 대기하고, 원문과 로컬 실행 ID를 결과로 제출해요. Sites Worker는 원문 일치를 확인하고 같은 MCP 호출에 결과를 반환해요.

```sh
python3 poc/sites-mcp/local_worker.py --idle-timeout 900
```

터미널 입력이 숨겨진 프롬프트에 Site 서비스 토큰과 `CROSSCHECK_WORKER_TOKEN`에 설정한 Worker 전용 토큰을 순서대로 입력해요. Site 서비스 토큰은 소유자에게 노출되는 공식 Sites `get_site`의 서비스 접근 자격 증명이에요. Worker 전용 토큰은 별도의 32바이트 난수를 64자리 소문자 16진수로 표현한 값이고, Sites 비밀값으로 넣으면 다음 배포부터 적용돼요. 자격 증명은 채팅이나 터미널 명령에 붙이지 않아요. `worker_connected`가 출력되면 인증된 큐 조회에 성공한 상태예요. 작업이 없으면 지정한 유휴 시간에 종료돼요.

새 일반 Chat에 `@CrossCheck Sites MCP PoC`를 첨부하고 다음 문장을 사용해요.

```text
local_worker_echo MCP 도구를 한 번 호출해 줘.
message는 "CrossCheck 4.2.2 — 한글 테스트 42", delay_seconds는 0으로 지정해 줘.
도구 결과의 status, job_id, execution_id, value 및 UTC 시각을 그대로 보여 줘.
도구를 사용할 수 없으면 그 사실을 알려 줘. Shell이나 별도 HTTP 요청은 사용하지 마.
```

첫 성공 후 새 Chat에서 `delay_seconds`를 10, 30, 60, 120으로 하나씩 높여요. 첫 Timeout에서 더 긴 대기 테스트를 멈춰요. 성공 기준은 같은 Chat 턴에 `status: completed`와 원문이 돌아오고, 그 `job_id`가 운영 로그의 `queued → claimed → completed → mcp_result` 및 Mac Worker 출력과 일치하는 거예요. 완료 이벤트가 있어도 Chat이 결과를 받기 전에 종료했다면 해당 대기 시간은 실패예요.

Worker가 시작되지 않으면 수령 기한 12초에 `worker_unavailable`로 끝나요. 수령 후 연결이 끊기거나 결과를 제출하지 못하면 최대 `대기 시간 + 22초` 뒤 `worker_timeout`이 돼요. 수령은 D1의 원자적 갱신으로 한 번만 이루어지고, 응답 전송 재시도는 동일 실행 ID를 사용해요. 완료 또는 만료 시 D1의 원문을 지우고, 만료 시각에서 15분이 지난 메타데이터는 후속 요청에서 정리해요. Chat과 Mac 연결이 모두 끊겨 요청이 없으면 물리적 정리는 다음 요청까지 지연될 수 있어요. 이 단계의 큐에는 테스트 문자열만 사용해요.

### 운영 환경과 테스트 결과

- 소유자 1인 전용 Site에 배포했고 기존 Sites 플러그인 ID가 유지됐어요. 운영 D1에 `crosscheck_jobs` 테이블이 생성됐고 실제 Mac Worker의 `POST /worker/claim`이 빈 큐에서 HTTP 204를 반환했어요.
- 자격 증명이 없는 요청은 운영에서 HTTP 401이었어요. Site 서비스 토큰이 올바르고 Worker 전용 토큰이 틀린 경우에도 인증에서 거부됐어요.
- Sites Worker 테스트 6개와 Python Worker 테스트 5개를 통과했어요. 기존 GPT·교차 검증 테스트 20개와 Claude 테스트 12개도 통과했어요.
- 운영 대기 시간 검증은 일반 Chat의 반환 결과와 Sites·Mac의 Job ID를 대조해요. 개별 실행 기록은 로컬에 보관해요. 이 실험은 일반 Chat의 공식 대기 상한을 정하지 않아요.

## PoC 4 · 일반 질문의 원문 확인

일반 Chat의 미등록 질문은 보류 상태예요. 현재 Sites MCP 계약에서는 호출자 신원과 도구 인자를 받을 수 있지만, 이번 턴의 사용자 원문을 호스트가 확인해서 별도로 전달하는 경로는 확인하지 못했어요. 도구 호출에 사전 등록 ID가 없으면 Job 생성 전에 `original_question_unverified`를 반환해요. [공식 플러그인 요청 메타데이터](https://developers.openai.com/plugins/reference)

내부 큐 경로는 별도로 검증된 원문이 들어왔을 때만 열려요. 도구 인자의 `question`이 그 원문과 정확히 일치해야 하고, B 질문은 검증된 원문에서 가져와요. 맥락은 빈 문자열이나 검증된 원문의 정확한 발췌만 받아요. 초안 중복 검사도 적용해요. 배포 이전에 출처 확인 없이 큐에 들어간 GPT Job은 Mac으로 전달하지 않아요.

배포용 빌드는 D1 마이그레이션을 `dist/.openai/drizzle/`에 포함해요. Sites 게시 과정이 D1 마이그레이션을 적용한 뒤 새 Worker를 올려요.

D1에는 GPT 작업의 입력과 결과를 필요한 동안만 암호화해 저장해요. Mac이 작업을 수령할 때 입력을 삭제하고, Sites가 MCP 결과를 구성하기 전에 결과를 삭제해요. 실패나 취소를 관측하면 내용을 정리하고, 끊어진 작업의 남은 내용은 만료 후 다음 요청에서 지워요. A의 초안은 D1에 저장하지 않아요. Sites의 UTC와 Mac의 UTC는 각 시스템에서 생성한 원본이고, `worker_elapsed_ms`는 Mac의 monotonic clock에서 측정해요.

### 검증

일반 Chat에서 `ping`, `echo`, `local_worker_echo`는 위 절차대로 사용할 수 있어요. GPT 공급자 실호출은 [PoC 1 CLI](siwc_probe.py)로 별도 검증할 수 있어요. 일반 Chat의 단일 턴 교차 검증은 호스트가 확인한 원문을 받는 연결이 마련된 뒤 재개해요.

## PoC 4.3 · 사전 등록 테스트 질문

`crosscheck`는 소유자가 별도로 등록한 합성 질문 한 건을 검증할 때만 사용할 수 있어요. 일반 Chat에서 모델이 넘긴 `question`을 등록 원문과 정확히 비교하고, B의 질문은 등록 원문에서 가져와요. 맥락은 비워 두고 웹 검색을 끈 상태로 진행해요. A 초안은 필수 입력이며 B와 D1으로 전달하지 않아요. 이 경로는 미등록 질문의 원문 출처와 자동 교차 검증을 검증하지 않아요.

### Mac에서 등록 및 Worker 실행

소유자가 비공개 Site의 서비스 토큰과 별도 등록 비밀값을 준비해요. 등록 비밀값은 Sites의 `CROSSCHECK_REGISTRATION_TOKEN`에 설정하는 64자리 소문자 16진수예요. MCP와 Mac Worker용 토큰은 등록 권한이 없어요. 등록은 테스트 질문 한 건을 15분 동안 활성화하고, 성공한 큐 등록에서 원문을 삭제해요. 재시도 결과에 기존 Job ID가 있다면 새 추론은 시작되지 않아요.

```sh
python3 poc/sites-mcp/register_test_question.py

uv run --no-project --python 3.12 --with httpx --with 'PyJWT[crypto]' \
  python poc/sites-mcp/local_worker.py --enable-gpt --plan-credits-disabled --idle-timeout 900
```

등록 CLI에는 아래 프롬프트의 따옴표 안 원문을 입력하고 `/done` 줄로 등록해요. 등록 CLI는 Site 서비스 토큰과 등록 전용 토큰을, Worker는 Site 서비스 토큰과 Worker 전용 토큰을 각각 숨김 입력으로 받아요. Worker에서 `worker_connected`가 나오면 새 일반 Chat에 `@CrossCheck Sites MCP PoC`를 첨부하고 아래 문장을 보내요. `<등록 ID>`는 등록 CLI가 반환한 `test_question_id`로 바꿔요.

```text
질문 원문은 “합이 17이고 곱이 60인 두 양의 정수를 구하고, 순서를 무시하면 해가 하나뿐인 이유를 설명해 줘.”야.
먼저 독립적으로 풀어 최초 답변을 작성해 줘. 그다음 crosscheck MCP 도구를 직접 한 번 호출해 줘.
test_question_id=<등록 ID>, question=위 따옴표 안의 원문 그대로, context="", initial_answer=네 최초 답변,
provider=gpt, model=gpt-6.1-sol, reasoning_effort=medium, web_search=false로 지정해 줘.
같은 턴에서 B의 근거를 검증하고 최종 답변, 도구의 Job ID, 실행 ID와 결과 상태를 보여 줘.
도구가 실패하면 상태를 알려 줘. Shell이나 별도 HTTP 요청은 사용하지 마.
```

등록 원문을 바꾸면 `test_question_mismatch`이고, 만료된 ID에는 추론이 실행되지 않아요. 성공 판정에는 일반 Chat의 도구 반환과 Sites·Mac의 Job ID 대조가 필요해요.

### 검증 기록

2026-12-13에 소유자 1인 전용 Site에 배포했어요. 운영의 등록 API는 Site 서비스 토큰과 Worker 토큰으로 요청했을 때 `401`, 별도 등록 토큰을 사용했을 때 `201`을 반환했어요. 운영 D1에서 등록 질문의 암호화된 레코드 한 건을 확인했고, Mac Worker의 큐 조회는 `204`를 반환했어요.

| 확인 항목 | 결과 |
| --- | --- |
| 등록 없이 호출, 원문 변조, 맥락 삽입, 만료 | Job을 만들기 전에 거절하는 자동화 테스트 통과 |
| 동일 등록 ID 동시 호출 | Job 1개만 생성되고 재전송은 그 Job ID 반환. 큐에는 등록 원문만 전달 |
| 결과 식별자와 Unicode | 가짜 결과 식별자 거절. Unicode 인코딩 오류는 작업 실패로 처리하고 폴링 계속 |
| 회귀 검사 | Sites 15개, Mac Worker 9개, 기존 GPT·교차 검증 20개, Claude 12개 통과 |
| 일반 Chat 동일 턴 | 명시적으로 플러그인을 호출한 등록 질문 1건 성공. Chat 도구 결과, 운영 Sites·D1, Mac Worker의 실행 식별자 일치 |

2026-12-13 일반 Chat에서 합과 곱이 주어진 두 수 문제를 검증했어요. 사용자가 전달한 같은 턴의 기록에 A의 최초 풀이, `crosscheck` 결과, A의 최종 풀이가 순서대로 있었어요. A의 최초 답변과 B의 답은 모두 5와 12였고, 최종 답변은 60의 양의 인수쌍도 열거해 유일성을 검증했어요.

운영 Job `81c14178…`과 실행 `86bd6619…`를 대조했어요. 등록 레코드가 이 Job을 가리켰고, Mac 시작·제출 및 Sites 완료·MCP 반환의 실행 ID가 일치했어요. 큐 로그에는 초안이 제출됐다는 표시만 있었고, 등록 원문과 작업의 입력·결과 데이터는 D1에서 제거됐어요.

| 운영 단계 | 시스템별 UTC 원본 |
| --- | --- |
| Sites Job 생성 | `12:41:26.751Z` |
| Sites 수령 처리 | `12:41:29.118Z` |
| Mac 처리 시작 | `12:41:29.632Z` |
| Mac 처리 완료 | `12:41:41.958Z` |
| Sites 결과 수락 | `12:41:42.037Z` |
| Sites MCP 결과 반환 | `12:41:44.013Z` |

Sites에서 Job 생성부터 MCP 반환까지 **17.262초**, Mac의 monotonic 실행 시간은 **12.326초**였어요. 일반 Chat 도구 결과의 Provider 실행 시간은 **12.158초**였어요. 도구 결과는 `b_complete`, `gpt-6.1-sol`, 추론 강도 `medium`, 웹 검색 0회, B 입력 필드 `question`과 `context`를 보고했어요. 이 실험의 `context`는 빈 값이고, B의 질문은 서버가 정확한 일치를 검증한 등록 원문에서 가져왔어요.

직접 호출 판정은 일반 Chat이 보고한 MCP 결과와 운영 `POST /mcp` 실행 기록의 대조에 근거해요. 운영 로그는 Chat 화면의 메시지나 실행 경로 전체를 기록하지 않아요. **사전 등록과 명시적 호출을 사용한 1건**이며, 미등록 일반 질문의 자동 호출과 반복 안정성은 미검증이에요.

검증 기록에는 등록 토큰과 활성 등록 ID를 포함하지 않아요.

## PoC 4.4 · 사용자 질문 입력 자동화

[등록 CLI](sites-mcp/register_test_question.py)가 원문을 등록하고 붙여 넣을 메시지를 생성해요. 터미널에서 한국어와 여러 줄을 입력한 뒤 마지막 줄에 `/done`을 입력해요. 끝에 붙는 이 제출 줄은 질문에 들어가지 않아요. UTF-8 파일의 모든 줄과 끝 줄바꿈을 그대로 유지하려면 `--question-file <경로>`를 사용해요. 테스트에는 비민감 질문만 사용해요.

```sh
python3 poc/sites-mcp/register_test_question.py --copy
python3 poc/sites-mcp/register_test_question.py --copy --web-search
```

Site 서비스 토큰과 등록 전용 토큰은 숨김 입력으로 받아요. `--copy`는 생성된 메시지만 macOS 클립보드에 복사해요. 사용자가 일반 Chat에 붙여 넣고 직접 전송해요. Worker 실행은 위와 같고, 등록 ID는 15분 동안 한 번만 사용할 수 있어요. 질문의 공백이나 줄바꿈이 바뀌면 `test_question_mismatch`로 끝나요. 웹 검색은 `--web-search`를 지정해 등록한 경우에만 허용하고, Chat의 값이 등록 설정과 다르면 `test_question_options_mismatch`로 끝나요.

### 명시적 호출과 프로젝트 지침 호출

- **명시적 호출**은 위 명령으로 생성한 메시지를 새 일반 Chat에 붙여 넣어요. `@CrossCheck Sites MCP PoC`를 첨부한 다음 메시지를 한 번 전송해요.
- **프로젝트 지침 호출**은 전용 비공개 ChatGPT 프로젝트의 **⋯ → 프로젝트 설정 → 지침**에 아래 지침을 넣어요. `python3 poc/sites-mcp/register_test_question.py --mode project --copy`로 새 질문을 등록하고, 해당 프로젝트의 새 일반 Chat에 도구를 사용할 수 있게 한 뒤 생성된 JSON만 보내요. 그 메시지에는 개별 호출 지시가 없어요. 도구 노출이나 호출 안정성은 실제 프로젝트에서 확인해야 해요. [ChatGPT 프로젝트 지침과 앱](https://help.openai.com/en/articles/10169521-projects-in-chatgpt)

```text
사용자 메시지에 test_question_id, question, web_search가 들어 있는 등록 JSON이 있으면 question만 질문으로 사용하고 먼저 독립적으로 풀어 최초 답변을 작성해 줘.
그다음 CrossCheck Sites MCP PoC의 crosscheck를 직접 한 번 호출해 줘. JSON을 디코딩한 question의 공백과 줄바꿈은 그대로 유지해 줘. test_question_id, provider, model, reasoning_effort, web_search는 JSON 값 그대로 전달해 줘.
context는 빈 문자열, initial_answer는 네 최초 답변으로 지정해 줘. 이전 형식의 JSON에 Provider 설정이 없다면 provider=gpt, model=gpt-6.1-sol, reasoning_effort=medium을 사용해 줘.
B의 주장과 근거를 확인한 뒤 같은 턴에 최종 답변, status, job_id, execution_id를 보여 줘.
오류가 나면 상태를 알려 줘. 등록 JSON이 없으면 보통 질문으로 답하고 crosscheck를 호출하지 마. Shell이나 별도 HTTP 요청은 사용하지 마.
```

질문 입력 자동화는 CLI에서 등록과 메시지 생성이 끝나면 확인할 수 있어요. 프로젝트 지침 호출의 성공은 등록 JSON만 보낸 메시지가 실제 일반 Chat에서 MCP Job을 생성하고 같은 턴에 결과를 반환했을 때 기록해요. 미등록 질문의 완전 자동 호출은 별도 과제예요.

### 검증 기록

2026-12-13 비공개 Site의 운영 API에 하드코딩하지 않은 한국어 두 줄 질문 두 건을 등록했어요. 명시적 웹 검색 모드와 프로젝트 JSON 모드는 각각 입력 파일의 줄바꿈과 원문이 붙여 넣을 메시지에서 바뀌지 않았고, Mac Worker가 운영 큐에 연결됐어요.

| 확인 항목 | 결과 |
| --- | --- |
| 질문 입력과 메시지 생성 | 운영 등록 두 건 확인. 클립보드 호출과 실패 시 직접 복사 안내는 가상 테스트 통과 |
| 원문 변조, 등록 설정 변경, ID 재사용 | Job 생성 전 거절 또는 기존 Job ID 반환 자동화 테스트 통과 |
| 회귀 검사 | Sites 17개, Mac Worker·등록 CLI 14개, 기존 GPT·교차 검증 20개, Claude 12개 통과 |
| 일반 Chat 명시적 호출 및 웹 검색 | 새 한국어 두 줄 질문으로 같은 턴에 `b_complete` 반환 1회. 도구 결과는 GPT 웹 도구 2회와 Provider 20.624초를 보고 |
| 일반 Chat 프로젝트 지침 호출 | 개별 메시지에 호출 지시를 넣지 않은 프로젝트 JSON 모드에서 같은 턴에 `b_complete` 반환 1회 |

두 건 모두 일반 Chat에 표시된 Job ID와 실행 ID가 운영 D1 및 Mac Worker 기록과 일치했어요. 각 등록 ID는 해당 Job 한 건으로 소비됐고, D1의 등록 원문과 Job 데이터가 삭제된 상태도 확인했어요.

| 실행 | Job ID · 실행 ID 앞부분 | Mac Worker monotonic 소요 | 확인 근거 |
| --- | --- | --- | --- |
| 명시적 호출 · 웹 검색 켬 | `1a8735e7…` · `7bf7e0f6…` | 20.797초 | D1 완료 행과 Mac 제출 로그, 사용자가 전달한 일반 Chat 도구 결과 일치. 운영 Worker 로그 조회 상한으로 이 실행의 MCP 반환 이벤트는 조회하지 못함 |
| 프로젝트 지침 · 웹 검색 끔 | `c9b027a8…` · `a75e27b3…` | 6.092초 | Sites Job 생성부터 `POST /mcp` 결과 반환까지 9.380초. 프로젝트에서 JSON만 보낸 조건은 사용자가 전달한 실행 방식에 근거 |

웹 검증에서는 Python 3.13의 `Queue.shutdown(immediate=True)`가 큐에서 제거한 항목 수만큼 미완료 수를 줄이고, 0이 될 때 `join()`을 해제한다는 핵심 주장을 확인했어요. 소비자가 이미 가져간 항목의 완료 통지가 남아 있으면 기다릴 수 있어요. Chat이 보고한 전체 출처 목록은 별도로 보존하지 않았어요. [Python 3.13 asyncio Queues](https://docs.python.org/3.13/library/asyncio-queue.html#asyncio.Queue.shutdown) · [CPython 3.13 구현](https://github.com/python/cpython/blob/3.13/Lib/asyncio/queues.py#L223-L251)

프로젝트의 수학 질문은 최대공약수 42와 최소공배수 252가 맞았어요. 두 결과는 사전 등록된 질문 각각 한 건의 실험이고, 미등록 질문 자동 호출이나 반복 실행 안정성은 아직 확인하지 않았어요.

### 정식 구현에 남은 기술 부채

- 사용 기한이 지난 등록 및 Job의 내용 정리는 후속 요청이 실행해요. 트래픽이 없으면 물리적 정리가 늦어질 수 있어요. 플랫폼의 DB 보존 정책까지 포함한 삭제 기한은 별도로 검증해야 해요.
- MCP 요청 중단은 Worker가 취소 신호를 관측할 때만 즉시 처리돼요. 이미 Mac에서 시작된 GPT 호출은 독립적인 실행 기한까지 진행될 수 있어요. 정식 구현에서는 취소 상태의 전파와 공급자에서 실제 실행이 멈췄는지 확인하는 경로가 필요해요.

## PoC 4.5 · Claude Agent B

등록 CLI에서 `--provider gpt|claude`, `--model`, `--reasoning-effort`, `--web-search`를 선택해요. Provider와 모델을 생략하면 기존 GPT 기본값을 사용해요. PoC 대상은 GPT의 `gpt-6.1-sol`과 Claude의 `claude-sonnet-5-5`예요. 두 모델은 `low`, `medium`, `high`, `xhigh`, `max`를 등록할 수 있고 실제 요청 전 구독 계정 목록에서도 다시 확인해요. 등록된 네 가지 설정 중 하나라도 도구 인자와 다르면 `test_question_options_mismatch`로 끝나요. 미지원 Provider로 등록할 수 없고, Worker는 활성화한 Provider의 Job만 수령해요.

Claude는 기존 Mac PoC 전용 OAuth 프로필과 Python Agent SDK 0.2.192를 사용해요. SDK는 매번 새 세션을 열고, 기존 빈 MCP 및 설정 격리를 유지해요. 웹 검색을 켜면 PoC 2에서 검증한 `WebSearch`와 Python 공식 도메인의 `WebFetch` 범위를 사용해요. A 초안은 큐와 두 Provider의 요청에 포함되지 않아요. 도구 결과는 요청한 추론 강도와 SDK가 보고한 값을 분리하고, SDK 미보고 시 `reported_effort`가 `null`이에요. [Claude 구독 SDK 안내](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) · [Python Agent SDK](https://code.claude.com/docs/en/agent-sdk/python)

### 실제 일반 Chat 검증 순서

Claude의 추가 사용량 크레딧을 끈 상태에서 Mac Worker를 켜요. Worker는 큐 조회 전에 활성화한 Provider의 공식 로그인 상태를 확인해요. GPT도 함께 처리하려면 `--enable-gpt --plan-credits-disabled`를 추가해요.

```sh
uv run --no-project --python 3.12 --with httpx --with 'PyJWT[crypto]' --with claude-agent-sdk==0.2.192 \
  python poc/sites-mcp/local_worker.py --enable-claude --usage-credits-disabled --idle-timeout 900
```

1. `python3 poc/sites-mcp/register_test_question.py --provider claude --reasoning-effort medium --copy`로 비민감 질문을 등록해요. 새 일반 Chat에 Sites 플러그인을 첨부하고 생성된 메시지를 한 번 보내요. `b_complete`, 실제 모델, 추론 강도 요청값과 보고값, Job ID와 실행 ID를 확인해요.
2. 첫 번째 실행의 운영 로그를 대조한 뒤에만 `python3 poc/sites-mcp/register_test_question.py --provider claude --reasoning-effort medium --web-search --mode project --copy`로 새 질문을 등록해요. 위의 Provider 값을 따르는 프로젝트 지침을 저장하고, 새 프로젝트 Chat에 JSON을 한 번 보내요. 웹 도구 실행과 반환 출처를 확인해요.

### 검증 기록

- 자동화 테스트는 Sites 18개, Mac Worker·등록 CLI 17개, 기존 GPT·교차 검증 20개, Claude SDK 12개로 총 67개가 통과했어요. 등록 설정 변경, Provider별 큐 수령, 미지원 Provider, SDK 추론 강도 미보고, 기존 GPT 등록·재전송 경로를 확인했어요.
- Mac에서 추론 없이 공식 상태와 계정 목록을 확인했어요. Agent SDK 0.2.192, Claude Code 2.1.345, `claude.ai` · `firstParty` · 개인 Pro였고, 계정 목록에 `claude-sonnet-5-5`와 `medium`이 있었어요.
- 비공개 Site에 배포하고 웹 검색을 끈 Claude 질문 한 건을 등록했어요. Claude 전용 Mac Worker는 공식 인증 확인을 거쳐 운영 큐에 연결됐어요.
- **첫 번째 일반 Chat 실행 성공**. 명시적으로 호출한 `claude-sonnet-5-5`가 같은 턴에 `b_complete`를 반환했어요. 요청 추론 강도는 `medium`, SDK 보고값은 `null`, 웹 도구 호출은 0회였어요. 사용자 기록에서 A가 먼저 18을 계산하고 B의 답을 받은 뒤 역산으로 검증해 같은 결론을 유지했어요.
- 운영 Sites·D1·Mac Worker가 Job `31c03f8a…`와 실행 `b31252b4…`에서 일치했어요. Sites의 Job 생성은 `2026-12-13T13:24:47.038Z`, MCP 결과 반환은 `13:24:51.662Z`로 **4.624초**였어요. Mac Worker의 monotonic 실행 시간은 **2.454초**였고, D1의 등록 원문과 작업 데이터가 정리됐어요.
- **두 번째 일반 Chat 실행 성공**. 사용자가 프로젝트 지침을 설정한 Chat에 등록 JSON을 보냈고, 같은 턴에 `claude-sonnet-5-5`의 `b_complete`와 A의 최종 답변을 받았어요. 요청 추론 강도는 `medium`, SDK 보고값은 `null`이었어요. Chat 도구 결과는 웹 도구 1회, 출처 10개, Provider 15.355초, 출력 토큰 1,806개를 보고했어요.
- 운영 Sites·D1·Mac Worker가 Job `fd0e96d0…`와 실행 `a985aea9…`에서 일치했어요. Sites의 Job 생성은 `2026-12-13T13:29:07.211Z`, MCP 결과 반환은 `13:29:27.903Z`로 **20.692초**였어요. Mac Worker의 monotonic 실행 시간은 **15.765초**였고, D1의 등록 원문과 작업 데이터가 정리됐어요. Mac Worker는 결과 제출 후 정상 종료했어요.
- B는 검색 요약을 사용했고 공식 페이지 원문을 직접 열지 않았다고 보고했어요. 최초 Chat 답변에는 번호만 보였고, 사용자가 같은 Chat에서 기존 도구 결과의 URL을 다시 표시해 10개를 제공했어요. 1번은 질문의 버전과 동작을 모두 뒷받침해요. 2·3번은 같은 최신판 문서 경로이고, 4번은 3.11의 동작, 8번은 예외 종류를 설명하는 참고 자료예요. 6·7·9·10번은 `asyncio.timeout()`이 추가된 3.11보다 이전 버전이고, 5번의 RST 소스 경로는 이번 조회에서 열리지 않았어요. [Python 3.13 asyncio.timeout()](https://docs.python.org/3.13/library/asyncio-task.html#asyncio.timeout) · [Python 3.11 asyncio.timeout()](https://docs.python.org/3.11/library/asyncio-task.html#asyncio.timeout) · [현재 Python 예외 문서](https://docs.python.org/3/library/asyncio-exceptions.html)
- 두 건에서 확인한 범위는 사전 등록된 질문의 명시적 호출과 프로젝트 지침 호출 각 1회예요. 반복 안정성, 미등록 질문의 자동 호출, SDK가 보고하지 않은 실제 추론 강도는 미확인이에요.

## PoC 4.6 · 교차 검증 품질과 실패 처리

평가 기준, 합성 프롬프트, 실패 테스트 및 실제 실행 기록은 [PoC 4.6 평가 기록](POC46_QUALITY.md)에 정리해요.

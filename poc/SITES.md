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

## PoC 4 · GPT Agent B

Site의 `crosscheck` 도구는 A의 최초 답변을 필수로 받아요. 큐와 Mac에는 질문, 필요한 맥락, 모델 설정만 전달해요. 이번 PoC에서 맥락은 빈 문자열이나 질문 원문에 이미 들어 있는 정확한 발췌로 제한해요. 정규화한 질문이나 맥락에 초안 전체가 반복되면 요청을 거절해요. 짧은 초안이 원래 질문과 겹쳐도 이 검사에 걸릴 수 있어요. 서버는 실제 Chat 사용자 메시지를 직접 조회할 수 없고, A의 초안을 바꿔 쓴 문장까지 판별할 수 없으므로 B의 의미상 독립성은 별도 검증이 필요해요.

배포용 빌드는 D1 마이그레이션을 `dist/.openai/drizzle/`에 포함해요. Sites 게시 과정이 D1 마이그레이션을 적용한 뒤 새 Worker를 올려요.

D1에는 GPT 작업의 입력과 결과를 필요한 동안만 암호화해 저장해요. Mac이 작업을 수령할 때 입력을 삭제하고, Sites가 MCP 결과를 구성하기 전에 결과를 삭제해요. 실패나 취소를 관측하면 내용을 정리하고, 끊어진 작업의 남은 내용은 만료 후 다음 요청에서 지워요. A의 초안은 D1에 저장하지 않아요. Sites의 UTC와 Mac의 UTC는 각 시스템에서 생성한 원본이고, `worker_elapsed_ms`는 Mac의 monotonic clock에서 측정해요.

### 실행

기존 Sign in with ChatGPT 로컬 프로필과 플랜 크레딧 비활성 상태에서 실행해요. 두 Sites 토큰을 입력하는 방식은 위와 같아요. GPT를 켠 Worker는 소유자 전용 Site의 요청만 수령하고, 종량제 키 없이 기존 OAuth Provider를 실행해요.

```sh
uv run --no-project --python 3.12 --with httpx --with 'PyJWT[crypto]' \
  python poc/sites-mcp/local_worker.py --enable-gpt --plan-credits-disabled --idle-timeout 900
```

새 일반 Chat에 `@CrossCheck Sites MCP PoC`를 첨부하고 아래 문장을 한 번 보내요.

```text
질문 원문은 “합이 17이고 곱이 60인 두 양의 정수를 구하고, 순서를 무시하면 해가 하나뿐인 이유를 설명해 줘.”야.
먼저 스스로 풀어 최초 답변을 확정해 줘. 그다음 crosscheck MCP 도구를 직접 한 번만 호출해 줘.
question에는 질문 원문만, context에는 빈 문자열, initial_answer에는 확정한 초안을 넣어 줘.
provider=gpt, model=gpt-6.1-sol, reasoning_effort=medium, web_search=false로 실행해 줘.
B의 답을 받은 뒤 두 풀이의 근거를 비교하고 최종 답변과 Job ID를 이 턴에 보여 줘.
도구 호출이나 B가 실패하면 내장 도구나 Shell로 대신 실행하지 말고 실패 상태를 알려 줘.
```

첫 실연동이 성공한 뒤 별도의 새 일반 Chat에서 질문을 “Python 공식 문서를 찾아 Python 3.12에서 이미 이벤트 루프가 실행 중인 같은 스레드에서 asyncio.run()을 호출할 수 있는지 출처와 함께 설명해 줘.”로 바꾸고 `web_search=true`로 실행해요. 자동 호출 여부는 플러그인을 첨부한 새 Chat에서 교차 검증이나 도구 호출 지시 없이 질문만 보낸 실행으로 기록해요. 수동 호출이 성공해도 자동 호출이나 A 초안의 작성 과정을 서버가 보장한다는 뜻은 아니에요.

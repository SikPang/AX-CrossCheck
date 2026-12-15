# PoC 4 · 일반 Chat의 단일 턴 교차 검증

## 실행

PoC 1과 2에서 로그인한 로컬 구독 프로필을 그대로 사용해요. 각 계정의 추가 크레딧 설정이 꺼진 경우에만 해당 플래그를 지정해요. 이 플래그는 사용자 확인을 저장하며, 구독 설정을 읽거나 바꾸지는 않아요. 한 번 설정하면 저장소 위치와 사용할 구독 플래그가 사용자 전용 환경에 기록돼요.

```sh
uv run --script poc/plugins/crosscheck-mcp-poc/server.py --configure-crosscheck --gpt-credits-disabled --claude-credits-disabled
codex plugin add crosscheck-mcp-poc@crosscheck-poc-local
```

두 번째 명령은 기존 로컬 마켓플레이스에 등록된 플러그인을 설치하거나 갱신해요. 설치 후 Mac용 ChatGPT 앱을 완전히 종료하고 다시 열어 새 일반 Chat에서 `@CrossCheck MCP PoC`를 선택해요. Desktop이 플러그인의 stdio 프로세스를 시작하므로 별도로 HTTP 서버를 실행할 필요가 없어요. [Desktop 로컬 MCP](https://developers.openai.com/plugins/deploy/desktop-only) · [패키지 및 로컬 설치](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)

0.2.2의 [실행 파일](plugins/crosscheck-mcp-poc/launch.sh)은 Desktop의 `PATH`에 사용자 설치 경로가 없을 때도 표준 위치에서 `uv`를 찾아요. 최초 설정 명령에서 준비한 패키지로 서버를 오프라인 시작해요.

### 첫 실행 · GPT 명시 호출

```text
먼저 스스로 풀어 초안을 작성한 뒤 CrossCheck의 crosscheck 도구를 한 번 호출해 줘. B는 gpt-6.1-sol, 추론 low, 웹 검색 끔으로 설정하고, 아래 원본 질문만 question에 넣어 줘. B가 돌아오면 근거를 검산하고 최종 답변과 실행 ID를 알려 줘.
원본 질문: 두 양의 정수의 합이 17이고 곱이 60이에요. 두 수와 해가 유일한 이유를 알려 줘.
```

도구 승인이 표시되면 그 사실을 기록해요. 승인 후 최종 답변을 받더라도 사용자 개입이 있었던 실행으로 기록해요. 최초 사용의 앱 선택과 전송 이후의 승인도 서로 구분해요.

### 자동 호출과 Claude

GPT 명시 호출이 성공한 뒤, 새 일반 Chat에서 같은 플러그인을 선택하고 도구를 언급하지 않은 질문을 한 번만 보내요. 예시 질문은 “서로 다른 세 양의 정수의 합이 9이고 곱이 24라면 세 수는 무엇이고 해가 유일한 이유는 무엇인가요?”예요. 먼저 호스트가 자동으로 도구를 호출했는지 확인해요. 호출이 없으면 재시도 없이 해당 실행을 미호출로 기록할 수 있어요.

GPT의 실제 Chat 흐름을 확인한 뒤 새 Chat에서 첫 실행의 논리 질문을 그대로 사용하고, 도구 호출 지시에서 B만 Claude `sonnet`으로 바꾸면 돼요. Claude는 `low`에서 한 번 실행하며, 나머지 실패·경계 조건은 로컬 가상 실행으로 확인해요. 선택하지 않은 플러그인이 일반 질문에서 자동으로 활성화되는지는 별도 실험이에요.

## 단계 기록과 독립성

- [`server.py`](plugins/crosscheck-mcp-poc/server.py)는 기존 `ping`·`echo`에 구조화된 `crosscheck`를 추가해요. MCP 스키마에서 `initial_answer`가 필수고 빈 초안도 거절해요. 구독 호출은 기존 Desktop 플러그인과 같은 로컬 stdio에서 받아요. PoC 3의 루프백 HTTP는 연결 도구만 실행해요. [MCP 도구 규격](https://modelcontextprotocol.io/specification/latest/server/tools)
- [`execute()`](plugins/crosscheck-mcp-poc/crosscheck.py)는 고유 ID와 시간 기록을 만들고 A의 초안을 로컬에 저장한 뒤, 별도로 조립한 B의 요청을 기록하고 워커를 시작해요. B 요청에는 원본 질문, 질문의 그대로 인용인 맥락, 선택 모델·강도·웹 설정과 고정 지침만 들어가요. 별도 생성된 대화 요약은 허용하지 않아요. Chat이 전달한 질문이 사용자 원문인지, 질문 자체에 A의 결론을 바꿔 말해 끼웠는지는 서버에서 독립적으로 알 수 없어요.
- [`provider_worker.py`](plugins/crosscheck-mcp-poc/provider_worker.py)는 GPT OAuth의 모델 확인·Responses SSE, Claude의 신규 SDK 세션을 기존 PoC 모듈에서 재사용해요. 정상 완료, 모델, 노력 설정과 웹 호출·출처 메타데이터를 반환해요. 인증·사용 한도·호출 오류·타임아웃·불완전 응답·필요한 웹 실행 실패는 B 완료로 기록하지 않아요. 추가 구독 호출로 자동 재시도하지 않으며 종량제로 전환하지 않아요. 자격 증명은 기존 공식 프로필과 제공사 연결 안에서만 사용해요. [ChatGPT OAuth 추론](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference) · [Claude SDK Python](https://code.claude.com/docs/en/agent-sdk/python)
- [플로우 스킬](plugins/crosscheck-mcp-poc/skills/crosscheck-flow/SKILL.md)은 A가 먼저 초안을 작성하고 B 결과를 검증하도록 요청해요. B의 응답과 출처는 신뢰할 수 없는 데이터로 표시해요. 서버는 도구에 전달된 초안이 B 실행보다 먼저 저장된 순서를 보장해요. 일반 Chat에서 실제로 초안을 얼마나 독립적으로 추론했는지, 도구를 자동 호출하는지, 웹 원문을 독립 확인하는지, 같은 턴에 최종 답변을 내는지는 실제 Chat에서 관측해야 해요.

기록은 Git 밖의 `~/.config/crosscheck-ai/crosscheck-poc4/runs/<ID>.json`에 저장돼요. 파일은 소유자 전용이에요. 공개 테스트 질문에만 쓰고 자격 증명이나 개인정보는 입력하지 않아요. 알려진 민감 값 패턴은 입력 및 반환에서 차단해요. 이 검사만으로 모든 민감정보를 식별할 수는 없어요.

```sh
uv run --script poc/plugins/crosscheck-mcp-poc/server.py --show-run <ID>
uv run --script poc/plugins/crosscheck-mcp-poc/server.py --observe-final <ID>
```

ChatGPT의 최종 메시지는 MCP 결과 이후 서버에 전달되지 않아요. `--observe-final`의 표준 입력에 사용자가 확인한 최종 답변을 넣으면 `operator_reported_chat`으로 기록해요. 이 관측은 검증 턴 후에 기록하는 단계예요. B 완료 상태와 실제 Chat 최종 관측 상태는 별도예요.

## 테스트와 실환경 관측

```sh
uv run --script poc/mcp_probe.py --fake-crosscheck
```

| 항목 | 확인 상태 |
| --- | --- |
| MCP 스키마, 기존 ping·echo, 누락 입력 거절 | 로컬 stdio 두 프로토콜 모드에서 통과 |
| A 선기록 → 독립 B 요청 → 구조화 결과 | 로컬 가상 Provider에서 통과 |
| 실제 GPT 요청 본문, 초안 누락·맥락 오염·인증·한도·타임아웃·검색 실패 | 네트워크 없는 테스트에서 통과 |
| 설치된 MCP → 실제 GPT 구독 → 웹 출처 | 별도 로컬 MCP 클라이언트에서 통과 |
| 일반 Chat GPT 명시 호출·A 최종 검증 | 첫 시도에서 직접 도구 연결을 발견하지 못함. Chat의 명령 실행이 `journal_unavailable`로 끝나 B 미실행 |
| 일반 질문에서 자동 호출 | 관측 대기 |
| 일반 Chat Claude 명시 호출·A 최종 검증 | 실제 GPT 결과 확인 후 진행 |
| 여러 실행의 안정성 | 미측정 |

### 실제 실행 기록

| 실행 ID | 관측 결과 |
| --- | --- |
| `8fa53ee457fe40b387e7e57969ce7716` | 사용자가 전달한 일반 Chat 기록에서 A는 답 후보 5와 12를 먼저 제시했어요. Chat은 네이티브 도구에 바로 연결되지 않는다고 보고한 뒤 명령을 실행했어요. `journal_unavailable`이 나왔고 이 ID의 저널 파일은 없어요. B 답변 없이 A가 인수분해 풀이와 실패 사실을 제공했어요. 직접 MCP 호출 성공이나 교차 검증으로 세지 않아요. |
| `20d688c9740e4c438d65be7d0ee5e9ac` | 설치본을 시작한 로컬 MCP 클라이언트 테스트예요. 초안은 테스트 문장이었고, B에게 보낸 데이터는 Python 3.12의 `asyncio.run()` 질문과 질문에 포함된 문장 “Use the Python 3.12 docs only.”였어요. `gpt-6.1-sol`, 보고된 `low`, 검색 1회, 7.141초에 완료했어요. B는 같은 스레드에 다른 이벤트 루프가 실행 중이면 호출할 수 없다고 답하고 공식 문서를 인용했어요. A의 실제 Chat 답변은 이 실행에 없어요. [Python 3.12 asyncio Runners](https://docs.python.org/3.12/library/asyncio-runner.html) |

Chat에서 명령 실행으로 대체하지 않도록 플러그인 지침에 명시했어요. 설치본을 갱신한 뒤에는 B 사용량이 생기지 않는 `ping`으로 실제 플러그인 도구 상세가 나타나는지 확인하고, 그 경우에만 다른 새 일반 Chat에서 명시 호출 질문을 한 번 실행해요.

0.2.1에서 사용자가 일반 Chat을 재시작한 뒤 시도한 직접 `ping`은 호출되지 않았어요. Chat은 도구가 목록에 없다고 답했고 파일·명령 대체 호출도 하지 않았어요. 해당 Mac의 `uv`는 `~/.local/bin`에 있어 기존 실행 명령이 시스템 디렉터리만 있는 `PATH`에서 실패하는 것을 재현했어요. 검색한 Desktop 로그에는 해당 서버의 시작 기록이 없어, 실제 Chat에서 도구가 노출되지 않은 원인까지 확인되지는 않았어요.

0.2.2 설치본을 `/usr/bin:/bin:/usr/sbin:/sbin`만 넘긴 별도 로컬 MCP 클라이언트로 실행했어요. `2025-11-25`와 `2026-07-28`에서 모두 `tools/list`가 세 도구를 반환했고 `ping`은 `pong`을 반환했어요. 이 재검증에 Agent B 호출은 없었어요.

사용자가 0.2.2에서도 플러그인을 명시적으로 첨부해 `ping`을 요청했어요. 일반 Chat은 도구가 없다고 응답했으며 네이티브 도구 실행은 관측되지 않았어요. 설치와 첨부 여부는 확인했고 해당 일반 Chat 세션의 서버 연결 여부는 아직 확인하지 못했어요. 입력창에 `/mcp`가 제공되는 경우 이 명령으로 서버의 표시 및 연결 상태를 점검할 수 있어요. 로컬 stdio 플러그인은 로컬에서 실행되는 스레드가 필요하지만, 그 조건을 충족하더라도 이 일반 Chat에서 도구가 제공되는가는 별도 실측이 필요해요. [Desktop 슬래시 명령](https://learn.chatgpt.com/docs/app/slash-commands) · [Desktop 전용 플러그인](https://developers.openai.com/plugins/deploy/desktop-only)

사용자가 같은 일반 Chat의 입력창에서 `/mcp` 메뉴도 표시되지 않는다고 확인했어요. 이 화면에서 서버를 진단할 수 있는 상태 목록을 확보하지 못했어요. 관측된 차단 지점은 **일반 Chat 세션의 MCP 도구 노출**이에요. PoC 3은 과거 화면을 재검토한 결과 도구 호출 경로를 확인할 수 없어 일반 Chat 직접 호출 판정을 미확인으로 바꿨어요. 일반 Chat의 자동 호출과 A 최종 검증도 미확인이며, 이 경로에서 Claude 구독 호출은 진행하지 않았어요. [PoC 3 판정 근거](MCP.md#검증-기록)

PoC 4.1에서 0.2.2의 포터블 매니페스트 명령 값이 서버 등록을 막았음을 확인했고, 0.2.3에서 등록과 Desktop의 프로세스 시작을 복구했어요. 재시작한 일반 Chat에서는 여전히 도구를 사용할 수 없다고 표시됐어요. [PoC 4.1 원인 분석](CONNECTION.md)

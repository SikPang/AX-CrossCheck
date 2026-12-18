# Week 1 — 개발·학습 기록 및 Week 2 인수인계

- 상태: Week 1 종료 (Day 1–5)
- 다음 단계: Week 2 Day 6 — ClaudeProvider
- 기록 기준: 정식 구현 커밋 [2ff0cd7](https://github.com/SikPang/AX-CrossCheck/commit/2ff0cd7ba184515efd1353632028918d343aaf84)
- 관련 기준 문서: [REQUIREMENTS.md](../REQUIREMENTS.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [AGENTS.md](../../AGENTS.md)

이 문서는 다음 학습 채팅을 위한 인수인계다. 제품의 기본 목적이나 기술을 처음부터 다시 설명하지 않고 실제 변경된 설계, 진행 상태, 학습 내용, 판단 근거 및 미완료 항목을 이어받는다. 설계 기준을 변경하는 문서가 아니며 이후 주차는 같은 폴더에 별도 파일로 기록한다.

## 1. 일정 및 실제 진행

주 5일 개발, 전체 4주 계획을 유지한다. Day는 개발 단계이며 실제 경과 일수와 구분한다. 전반 2주에는 CrossCheck AI MVP, 후반 2주에는 AX·데이터 처리 및 업무 자동화 확장과 포트폴리오 완성을 목표로 한다.

| 일정 | 실제 구현·검증 내용 | 상태 |
| --- | --- | --- |
| Day 1 | 기술 타당성 PoC, 아키텍처 확정 | 종료 |
| Day 2 | 요구사항·개발 지침, Python 환경 초기화 | 완료 |
| Day 3 | Domain 모델, ProviderPort, MockProvider | 완료 |
| Day 4 | Orchestrator, 시간 예산·취소·결과 계약 | 완료 |
| Day 5 | GPTProvider, SSE, 공식 ChatGPT OAuth | 구현 완료, 정식 실호출 미검증 |
| Day 6 | ClaudeProvider, SDK 및 실행 격리 | 다음 단계 |

최초 계획은 Week 1에 두 Provider와 최소 E2E까지 완료하는 것이었으나, PoC 및 GPT 인증·비동기 실행 안정성에 시간을 더 투자했다. Claude, Worker, 로컬 API, 통합 검증과 품질 실측이 뒤로 이동했다. 일정 변경이 P0 범위 축소나 전체 통과를 뜻하지는 않는다.

## 2. Day 1: PoC 결과와 남은 기술 부채

- 공식 ChatGPT 구독 OAuth Responses API 및 개인 Claude Agent SDK 실행 경로를 실제 검증했다.
- 실제 일반 Chat에서 비공개 Sites MCP, D1, Mac Worker를 통해 GPT 또는 Claude B의 결과를 같은 턴에 수신하고 비교한 성공 사례 총 6건을 기록했다.
- PoC 4.5의 Claude E2E 두 건은 Chat에 표시된 Job/실행 ID와 운영 기록이 일치했다. 요청 effort와 실제 보고 effort를 구분했으며 SDK가 effort를 보고하지 않은 경우 null로 남겼다. 검색 요약 사용은 원문 조회와 구분했다.
- PoC 4.6에서 Claude B의 답변 첫머리에 나온 잘못된 값이 A의 정답에 반영되지 않은 사례를 관측했다. 합성 C1–C5에서 정답 유지, 오답 수정, 실패 시 교차 검증 미완료 표시를 검증했다. 이는 정량적 정확도 향상의 증명이 아니다.
- PoC 4.6의 GPT 사례 한 건은 운영 Job 및 MCP 반환 성공 이후 Chat 응답 중단으로 분류했다. 최초 B 결과와 같은 턴 A의 비교 검증은 미확인이다. 중복 등록 요청은 거절됐으며 A는 공식 근거에 따른 정답을 유지하고 교차 검증 미완료로 표시했다. 중단의 정확한 원인은 미확인이다.
- 기술적 실현 가능성 PoC는 종료했다. 추가 PoC 대신 정식 개발로 전환했다.

추가 실험에서는 결과를 보존하여 Worker 재시작 이후 동일 Job·실행 ID로 재조회하고, 중복 추론 방지, 타 사용자 및 미인증 접근 차단, TTL 만료를 확인했다. 격리 환경 결과이며 저장 전 중단과 실제 일반 Chat의 같은 턴 자동 복구는 검증되지 않았다.
일반 Chat 단독·자체 재검토·CrossCheck의 비교 평가를 위한 12문항과 평가 기준을 사전 등록했지만 실제 비교 실측은 0건이었다. MVP 완성 이후 진행한다.

근거:
- [PoC 4.5: fc6296e](https://github.com/SikPang/AX-CrossCheck/commit/fc6296e)
- [PoC 4.6: ec71caa](https://github.com/SikPang/AX-CrossCheck/commit/ec71caa)
- [PoC 최종 종료: 991489a](https://github.com/SikPang/AX-CrossCheck/commit/991489a)
- [최종 보고서](../../poc/POC_FINAL_REPORT.md)
- [추가 복구 실험 및 품질 평가 계획](../evaluation/additional/README.md)

## 3. 확정된 설계 및 최초 계획과의 차이

```mermaid
flowchart TD
    U[사용자] --> A[일반 ChatGPT: Agent A]
    A --> S[Sites MCP Gateway]
    S --> D[(Cloudflare D1)]
    W[Mac Worker] <-->|Sites HTTPS API| S
    W --> O[Orchestrator]
    O --> G[GPTProvider]
    O --> C[ClaudeProvider]
    G --> GP[OpenAI Responses API]
    C --> CP[Claude Agent SDK]
```

- A와 B를 로컬에서 병렬 추론하는 초기 구상 대신 실제 일반 ChatGPT가 A를 담당하고 선택된 B를 독립 실행한다. 최종 비교 및 수정의 책임은 A에 있다.
- 사전 등록된 원문과 설정을 검증한다. 공백·줄바꿈·Unicode를 임의로 변경하지 않는다. MVP의 context는 빈 문자열이며 B는 새 독립 요청/세션을 사용한다.
- 최초에 검토한 A 초안 보존 방식은 채택하지 않았다. A의 초안은 MCP 입력 검증에만 사용하고 B, 큐, DB, Worker 및 일반 로그에 전달하지 않는다.
- D1은 등록·Job·결과의 권위 저장소다. 결과 저장과 Chat 전달을 분리하며 등록·실행 상태, Provider 결과, 호스트 수신 상태를 구분한다. 같은 Job의 재조회·전송 재시도로 새로운 추론을 일으키지 않는다.
- 공식 구독 인증 및 토큰은 Mac 로컬에서 관리한다. Sites에는 구독 OAuth 토큰을 저장하지 않는다.
- FastAPI는 로컬 등록·설정·조회 API다. MCP 요청을 직접 받거나 추론을 직접 수행하는 서버가 아니다. Worker 실행 진입점과 분리한다. PostgreSQL은 P1 비민감 이력·평가용이고 제2의 Job 권위 저장소가 아니다.
- 기존 PoC 및 평가 기록을 보존한다. 필요한 검증된 코드와 계약만 정식 모듈로 이전하며 PoC를 통째로 import하지 않는다.
- 정확한 설계 및 외부 계약은 ARCHITECTURE.md와 REQUIREMENTS.md를 따른다.

## 4. Day 2: 개발 환경 및 지침

Python 3.12, uv, Pydantic, pytest, pytest-asyncio, Ruff, FastAPI 기반을 확정했다. 프로젝트 이름 및 FastAPI 제목을 CrossCheck AI로 정리했다. 기존 잠금 패키지 버전을 유지하면서 필요한 직접 의존성을 등록했다. 루트 AGENTS.md를 추적할 수 있도록 변경하고 개인 override 설정은 계속 제외한다.

- 환경 초기화: [a54f77d](https://github.com/SikPang/AX-CrossCheck/commit/a54f77d)
- 기존 /health 테스트는 200 OK와 JSON 상태를 검증했다.
- FastAPI의 핵심 API는 아직 작성하지 않았다.

## 5. Day 3: Domain, Port, Mock

| 구성 | 책임 |
| --- | --- |
| app/domain/enums.py | Provider, ReasoningEffort, JobState, ProviderErrorCode 등 |
| app/domain/models.py | ProviderOptions, VerifiedJobInput, ProviderResult, WebEvidence 및 사용량·출처 모델 |
| app/application/ports.py | 비동기 ProviderPort 계약 |
| MockProvider | 외부 호출 없이 성공·실패·지연 상황을 재현 |

사용자가 핵심 모델과 Port/Mock을 직접 구현했다. 모델 및 Provider 조합, 원문 보존, 크기·예산 경계, 성공·실패 조합을 검증한다. Provider별 실제 보고값은 요청값과 구분하고 미보고값은 None으로 남긴다.

리뷰 과정에서 수정한 결함:
- 검증 후 모델을 수정하면 불변 조건이 깨짐 → frozen 모델 및 중첩 객체 불변성 적용, 가변 컬렉션 대신 튜플을 사용.
- 잘못된 Unicode가 모델 생성 후 직렬화에서 실패 → 답변 및 저장할 메타데이터의 UTF-8 유효성을 생성 시 검증.
- 웹 근거와 모델·effort 보고값의 모순 → 어댑터 정규화 및 Orchestrator의 최종 계약 검증으로 책임을 분리.
- 실행 예산 관리 주체가 불분명 → Orchestrator가 예산을 집행하고 Provider가 취소를 전파하도록 계약 명시.

Day 3 마지막 Codex 보고: pytest 90개, Ruff lint/format 및 diff 검사 통과.

학습한 개념: Domain과 외부 I/O 분리, Enum/StrEnum, Pydantic BaseModel/ConfigDict, model_validator, StrictBool, 타입 힌트·반환 타입, 인스턴스 메서드·클래스 메서드·정적 메서드, Provider 인터페이스, 의존성 주입, 비동기 메서드, 불변성, Mock 및 계약 테스트. 다뤘던 주제의 기록이며 모든 개념의 숙련도까지 증명하는 것은 아니다.

## 6. Day 4: Orchestrator

app/application/orchestrator.py를 사용자가 직접 구현했다. 요청 Provider 선택, 예산 관리, 실행, 취소, 예외의 공통 오류 변환, 반환 타입 및 요청/보고 메타데이터·웹 근거 검증을 담당한다. A의 답변 비교나 DB 직접 접근은 책임이 아니다.

| 기존 방식 및 문제 | 변경한 방식과 이유 |
| --- | --- |
| asyncio.timeout 내부에서 Provider 직접 실행. 어댑터가 CancelledError를 삼키면 예산 초과 후에도 성공 가능 | 독립 Task 및 시간 예산 관리. 시간 만료/호출자 취소 시 Task를 취소하고 로컬 리소스 정리를 기다리며 늦게 반환된 성공을 거절 |
| 웹 검색 실패나 기록 부재에도 성공 가능 | 웹 검색 요청 시 완료된 웹 이벤트, 식별 가능한 HTTP(S) 출처 및 근거 정합성을 요구. 실패·미완료·누락은 web_search_failed |
| 결과의 요청 모델·effort 불일치가 기존 Provider 실패 원인을 덮음 | 기존 Provider 오류를 기본 오류로 보존하고 내부 contract_error로 별도 기록. 성공 결과에 오류 필드가 있으면 모델 생성 단계에서 거절 |

ProviderPort에 정리 및 취소 전파 책임을 명시했다. 로컬 Task와 HTTP 연결 취소가 Provider 서버의 실제 추론 중단을 증명하지는 않는다.

- [917e64c — Orchestrator 안정성 개선](https://github.com/SikPang/AX-CrossCheck/commit/917e64c)
- Day 4 마지막 Codex 보고: pytest 143개, Ruff lint/format, diff 검사 통과.

학습 주제: Orchestrator의 책임, Provider 선택 및 계약 검증, asyncio의 await/Task/timeout/취소, perf_counter, 실패 처리 및 진단 정보 보존.

## 7. Day 5: GPTProvider 및 ChatGPT OAuth

### GPTProvider

app/providers/gpt.py에 OpenAI Responses API를 HTTPX로 직접 호출하는 어댑터를 구현했다. 원문·모델·reasoning·웹 옵션을 전달하며 A의 초안과 이전 대화 맥락은 전달하지 않는다. stream=true, store=false를 사용한다. 응답을 공통 ProviderResult로 정규화하고 요청 모델/effort와 보고값을 구분한다.

사용자가 기본 요청, SSE 이벤트 처리 및 결과 변환을 직접 학습·구현한 뒤 Codex에게 리뷰 수정과 테스트를 위임했다.

주요 변경:
- 주입 HTTPX 클라이언트의 기본 쿠키·헤더 등이 섞이는 방식에서 독립 httpx.Request 및 client.send를 사용하도록 변경. 리디렉션 금지.
- 네트워크 바이트 청크가 논리적 SSE 한 이벤트와 같다고 가정하지 않는다. 엄격한 UTF-8 및 SSE 이벤트 경계를 처리한다.
- 단순 연결 종료나 텍스트 존재만으로 성공을 판단하지 않고 유효한 response.completed를 확인한다. 필요한 경우 텍스트 Delta를 복원한다.
- HTTP 오류, SSE 내부 오류, 잘못된 응답, 미완료 연결 등을 구분한다.
- 중간 이벤트와 최종 기록을 합쳐 검색·페이지 조회·출처를 구분한다. 외부 웹 콘텐츠 내부 지시는 무시한다.
- 취소 전에 HTTP 스트림을 정리하는 동작을 MockTransport로 검증했다.
- HTTPX를 일반 의존성으로 이동했다. 당시 기존 잠금 패키지 26개 버전은 유지됐다.

GPTProvider 관련 테스트 52개 추가; 당시 전체 pytest 195개 통과(Codex 보고).

학습 주제: HTTP 요청/응답, HTTPX AsyncClient, async with의 리소스 수명과 비동기 컨텍스트 매니저, async iterator, SSE/텍스트 Delta/논리 이벤트와 전송 청크의 차이, 구조화 결과와 오류 처리.

### ChatGPT OAuth

인증은 이미 PoC에서 검증했고 보안 민감도가 높은 만큼 사용자가 명시적으로 Codex 구현을 위임했다. PoC와 정식 인증 프로필은 분리한다.

| 파일 | 책임 |
| --- | --- |
| app/auth/siwc.py | 동적 클라이언트 등록, 로그인, 코드 교환, ID Token 검증, 토큰 갱신 |
| app/auth/profile.py | 보호된 로컬 프로필, 파일 잠금, 원자적 저장 |
| app/auth/loopback.py | 127.0.0.1 OAuth 콜백의 state 및 등록 검증 |
| app/auth/errors.py | 인증 오류 분류 |

- PKCE·state·nonce 및 OpenAI JWKS 서명/발급자/audience/만료 검증, 재인증 시 동일 계정 검증.
- 로그인 성공과 chatgpt.tokens.use.direct 구독 사용 권한을 구분한다.
- 로컬 프로필 경로는 `$HOME/.config/crosscheck-ai/siwc/`이며 소유자 전용 권한으로 저장한다. 실제 인증 정보는 저장소에 포함하지 않는다.
- 회전 Refresh Token의 동시 갱신을 프로세스 간 잠금으로 방지하고, 갱신 도중 호출자 취소가 발생해도 교체 토큰 저장과 HTTP 정리 후 취소를 전파한다.
- GPTProvider에 auth.get_access_token 비동기 콜백을 주입하여 인증과 모델 호출을 분리한다.
- 구독 권한 누락, 만료, 갱신 실패를 명시적으로 구분한다. API Key나 추가 유료 크레딧으로 자동 전환하지 않는다.
- 개인용 단일 계정 MVP 기준이다. 다중 계정 관리 및 로그아웃·토큰 폐기는 미구현이다.

[2ff0cd7 — 정식 인증 모듈](https://github.com/SikPang/AX-CrossCheck/commit/2ff0cd7ba184515efd1353632028918d343aaf84)

인증 테스트 46개(합성 토큰, MockTransport, 로컬 루프백), 전체 pytest 241개, Ruff lint/format 및 diff 검사 통과(Codex 보고). 정식 모듈의 실제 로그인과 추론은 미검증이다. ChatGPT가 인증 변경의 푸시된 코드를 검토했으나 테스트를 별도로 재실행하지는 않았다.

학습 주제: OAuth 권한 위임, PKCE, loopback, ID/Access/Refresh Token과 scope, 토큰 회전 및 동시성, 인증 모듈과 Provider의 책임 분리.

## 8. 개발 및 지도 방식 (다음 채팅 필독)

사용자는 C#·C/C++ 기반 경력 개발자이며 Python 및 AI 백엔드를 탑다운으로 학습한다.

- 사용자가 핵심 신규 기능과 설계 판단을 직접 수행한다. ChatGPT는 다음 단계, 구현 방법, 기술 개념, GitHub 검토를 담당한다. Codex는 테스트 작성, 독립 리뷰, 발견된 결함 수정 및 명시적으로 위임된 구현을 담당한다.
- 새로운 구현 지도는 무엇을 만드는지 및 왜 필요한지부터 설명한다. 작성할 파일/위치, 필요한 import를 포함한 코드, 함수의 역할과 입력·출력/흐름, 새로운 개념을 알려준다. Python 고유 문법은 필요 시 C#과 비교한다.
- 함수를 설명할 때 상세 문법만 설명하지 말고 시스템에서 그 함수가 하는 일을 먼저 설명한다.
- 함수 선언부를 임의로 여러 줄로 나누지 않는다. 예: `async def execute(self, job: VerifiedJobInput) -> ProviderResult:`. 실제 코드 포맷팅은 프로젝트 도구 적용과 구분한다.
- 반복적인 테스트 작성과 리뷰 수정은 사용자에게 직접 요구하지 않는다. Codex에게 위임하고 기존 구현 방식 → 문제 → 수정 방식 → 수정 이유를 설명한다.
- 사용자가 설명만 원하거나 구현을 위임하면 그 요청 범위를 따른다. 불필요한 구현 과제, 학습 테스트, 반복적인 질문을 만들지 않는다.
- 사용자가 "다음"이라고 하면 직전 단계 이후의 적절한 다음 작업으로 진행한다. 새 개념이라면 개념 설명을 함께 제공한다.
- 사용자에게 커밋 메시지를 추천하지 않는다. 승인받은 Codex 작업의 테스트 및 Push는 AGENTS.md에 따른다.
- 실제 GitHub 코드와 보고를 구분한다. 테스트 미실행을 통과로 주장하거나 PoC 성공을 정식 E2E 성공으로 간주하지 않는다.
- 실제 추론, 인증 변경, 추가 유료 사용, 운영 배포는 별도 명시적 승인 없이 하지 않는다. 기본 보안 규칙은 AGENTS.md를 그대로 따른다.
- 학습 속도를 위해 이미 구현한 기능을 불필요하게 재작성하거나 추가 PoC·미세 개선을 반복하지 않는다. P0 안정성을 우선하고 AX 확장 일정은 유지하되 현실적인 범위에서 조정한다.

## 9. 다음 구현 및 미완료 사항

| 항목 | 상태 |
| --- | --- |
| Domain/Port/Mock/Orchestrator | 구현 및 단위 검증 완료 |
| GPTProvider 및 ChatGPT OAuth | 구현 및 오프라인 검증 완료 |
| ClaudeProvider | 미구현; 다음 |
| Queue Client 및 Mac Worker 정식 구현 | 미구현 |
| FastAPI 핵심 로컬 API | 미구현 |
| 정식 Sites Gateway/D1 통합 및 결과 저장·복구·권한·취소·TTL | 미완료; PoC 있음 |
| 정식 코드 실제 Provider 및 일반 Chat E2E | 미검증 |
| PostgreSQL 및 React UI | P1 미구현 |
| 12문항 품질 비교 실측 | 사전 등록 완료, 미실행 |

Week 2 잠정 순서: Day 6 ClaudeProvider → Day 7 Queue Client/Worker → Day 8 FastAPI → Day 9 Sites/MCP 통합·결과 복구 → Day 10 핵심 E2E 검증. P1 PostgreSQL/React/실행 환경은 P0 진행 상태와 잔여 시간을 기준으로 배치한다. Day 배정은 확정 일정이 아니라 조정 가능한 학습 가이드다. 전체 계획과 제품 완료 기준은 기준 문서를 우선한다.

Day 6의 핵심은 Claude Agent SDK의 비동기 이벤트와 자식 프로세스/환경 변수·인증 격리를 이해하고 ClaudeProvider를 기존 ProviderPort/ProviderResult에 연결하는 것이다. PoC에서 검증된 구현 및 공식 SDK를 참조한다. 필요할 때만 의존성을 추가하고 GPTProvider·Domain·Orchestrator를 불필요하게 재설계하지 않는다. 실제 로그인·추론은 사용자 승인 후에만 수행한다.

Week 2를 시작할 때 Day 1 이전 조사나 PoC를 반복하지 않는다. 최신 저장소 코드, 기준 문서, 이 인수인계를 읽고 Day 6부터 개발·학습을 이어간다.

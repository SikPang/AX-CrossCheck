# CrossCheck AI — 시스템 아키텍처

- 상태: Day 2-3 설계 기준안 (2026-12-15)
- 기준 커밋: `fd064df`
- 상위 요구사항: [REQUIREMENTS.md](REQUIREMENTS.md)
- 적용 범위: 개인용 MVP(P0) 및 P1 확장. 이 문서는 설계이며 구현 완료를 뜻하지 않는다.

## 1. 설계 결정

| 결정 | 이유 |
|---|---|
| 일반 ChatGPT를 Agent A로 유지 | 사용자가 실제로 사용하는 Chat 안에서 비교 검증한다. 자체 채팅 UI나 Codex로 대체하지 않는다. |
| 비공개 Sites MCP + D1 + 로컬 Mac Worker 유지 | PoC에서 검증한 연결 경로를 유지한다. 구독 자격 증명을 클라우드로 전송하지 않는다. |
| 등록 원문을 B 입력의 유일한 출처로 사용 | A가 생성한 질문이나 초안이 B의 독립성을 훼손하지 않도록 한다. MVP에서는 빈 context만 허용한다. |
| 로컬 모듈러 모놀리스 + 별도 Worker 프로세스 | 초기에는 분산 서비스의 운영 부담을 피한다. API 서버의 재시작이나 다중 실행으로 Worker가 중복 시작되지 않도록 분리한다. |
| D1을 등록·Job·결과의 권위 저장소로 사용 | 원자적 청구, 멱등성 및 복구 정책을 한 곳에서 관리한다. PostgreSQL은 P1의 로컬 이력·평가용이며 실행 상태의 두 번째 권위 저장소가 아니다. |
| 결과 저장과 응답 전달 분리 | 결과가 커밋된 이후 전달이 실패하면 재추론 없이 조회할 수 있어야 한다. |
| Provider별 어댑터 및 프로세스 격리 | 공식 인증 경로와 세션 격리를 유지하고, Claude 런타임의 환경 변경 및 블로킹 호출이 API 서버에 영향을 주지 않게 한다. |

## 2. 구성 및 신뢰 경계

```mermaid
flowchart TD
    U[사용자] --> UI[로컬 CLI / P1 React UI]
    UI --> API[FastAPI: 로컬 관리 API]
    API -->|등록 요청 HTTPS| GW[비공개 Sites MCP Gateway]
    API -->|등록 ID와 Chat용 메시지| UI
    U -->|메시지 직접 전송| A[일반 ChatGPT: Agent A]
    A <-->|MCP crosscheck / get_crosscheck_result| GW
    GW <--> D1[(D1: 등록 / Job / 암호화 결과)]
    W[로컬 Worker] <-->|HTTPS claim / complete / 취소 확인| GW
    W --> O[Orchestrator]
    O --> G[GPT 어댑터: 격리 실행]
    O --> C[Claude 어댑터: 격리 실행]
    G --> GPT[구독 OAuth Responses API]
    C --> CL[구독 OAuth Claude Agent SDK]
    W -. P1 비민감 이력 .-> PG[(로컬 PostgreSQL)]
    API -. P1 조회 .-> PG
```

- Sites: JavaScript Worker로 MCP 계약, 소유권 검사, 질문 등록, 작업 큐, 결과 조회를 담당한다.
- Mac: Python Worker가 외부로 HTTPS 요청을 보내는 구조다. 로컬 API를 인터넷에 공개하지 않는다.
- FastAPI: 로컬 등록·설정·상태/이력 조회 인터페이스다. ChatGPT의 MCP 요청을 직접 받는 서버가 아니다. 로컬 Worker와 실행 진입점은 분리한다.
- React: 질문 입력, Provider 설정, 메시지 복사, 허용된 이력 조회를 담당한다. 사용자가 직접 Chat에 전송하며 브라우저 자동 전송은 구현하지 않는다.
- PostgreSQL: P1에서 비민감 실행 이력 및 평가 데이터를 저장한다. D1 결과 본문을 기본 복제하지 않는다.

## 3. 기술 스택

| 영역 | 기술 | 시점 |
|---|---|---|
| 언어 및 환경 | Python 3.12, uv, uv.lock | Week 1 |
| 로컬 API 및 계약 | FastAPI, Uvicorn, Pydantic | Week 1 |
| I/O 및 실행 | asyncio, HTTPX, 비동기 subprocess | Week 1 |
| GPT | 공식 구독 OAuth, Responses API SSE, 기존 인증 검증 참조 | Week 1 |
| Claude | 공식 개인 구독 OAuth, Claude Agent SDK (PoC 0.2.192 기준), 신규 격리 세션 | Week 1 |
| 클라우드 | 비공개 ChatGPT Sites, JavaScript Worker, D1 | Week 1–2 |
| 테스트/품질 | pytest, pytest-asyncio, Ruff, 기존 Sites Node 테스트 | Week 1 |
| 이력/DB | PostgreSQL, SQLAlchemy 2.x, Alembic | Week 2 |
| UI | React, TypeScript, Vite | Week 2 |
| 개발 실행 환경 | Docker Compose (DB 등 로컬 의존 서비스), GitHub Actions | Week 2 이후 |
| 선택적 AX 확장 | pandas, openpyxl, pgvector/RAG, n8n, Webhook, Sheets | Week 3–4 |

패키지 버전은 PoC 호환성과 실제 설치 테스트를 기준으로 고정한다. 구독 인증 프로필과 Provider 런타임은 Mac에 유지하며, 컨테이너로 옮기는 것을 전제하지 않는다. LangChain/LangGraph, Redis/Celery, Kubernetes는 MVP에서 도입하지 않는다.

## 4. 모듈 책임과 의존성

| 모듈 | 책임 | 책임이 아닌 것 |
|---|---|---|
| Domain / Contracts | Provider 옵션, 검증된 질문, 실행 요청/결과, 상태 및 오류 계약 | 네트워크, 인증, SQL |
| Application / Orchestrator | Provider 선택, 실행 예산, 실패 분류, 결과 검증 | A의 최종 판단, D1 직접 접근 |
| Provider adapters | GPT/Claude 호출, 공식 인증, 이벤트/출처 추출, 공통 결과 변환 | Job 생성·등록, A 초안 접근 |
| Queue client | Sites HTTPS 통신, claim/complete/status, 안전한 전송 재시도 | 추론 재시도 결정, 직접 DB 접근 |
| Local Worker | Job 수령, 실행 ID, Orchestrator 호출, 결과 제출, 종료/취소 | FastAPI HTTP 요청 처리 |
| Local API | 등록 프록시, 설정, 로컬 조회, UI용 응답 | 추론 직접 실행, 중복 Worker 시작 |
| Sites Gateway | MCP 스키마, 등록 원문/옵션 검증, 소유권 확인, D1 상태 전이/결과 수명 | OAuth 토큰 저장, A 답변 평가 |
| History repository (P1) | 비민감 실행 메타데이터 기록·조회 | 작업 청구 권한, Job 상태 변경 |

의존성은 진입점(API, Worker) → Application → Domain/Port 방향으로 둔다. Provider 및 Queue 구현은 Port를 만족하는 외부 어댑터이며 진입점에서 주입한다. FastAPI 의존성을 Domain 또는 Provider 계약에 도입하지 않는다. PoC를 정식 패키지에서 통째로 import하지 않고, 검증된 인증·프로토콜 경계와 테스트를 참조해 필요한 코드를 이전하거나 재구성한다.

## 5. 데이터 계약 (논리 설계)

| 데이터 | 주요 필드 |
|---|---|
| Registration | registration_id, owner_id, question, provider_options, expires_at, consumed_job_id |
| ProviderOptions | provider, model, reasoning_effort, web_search |
| CrosscheckToolInput | test_question_id, question, context(빈 문자열), initial_answer, ProviderOptions |
| VerifiedJobInput | job_id, 검증된 등록 question, 빈 context, ProviderOptions, 실행 예산 |
| ProviderResult | outcome, answer(성공 시), evidence, requested/reported model·effort, duration, token_usage(보고된 경우), error_code(실패 시) |
| WebEvidence | search_performed, page_fetch_performed, 도구별 상태·대상 URL, 출처 유형, claim_status |
| JobRecord | job_id, registration_id, owner_id, state, execution_id, timestamps, outcome, result_expires_at |
| DeliveryEvent | job_id, execution_id, 단계, UTC 시각, 관측 출처 |

논리 이름은 내부 모델 기준이다. 초기 Sites 호환 계층에서는 기존 `test_question_id`, `b_complete`, `structuredContent` 등 외부 계약을 유지한다. 응답 버전 또는 호환 어댑터 없이 운영 계약을 변경하지 않는다. 정확한 질문 비교는 Unicode 정규화나 trim 없이 수행하고 UTF-8 바이트 길이와 유효성을 검사한다. A 초안은 MCP 입력 검증에만 사용하며 DB, Worker, Provider, 일반 로그로 보내지 않는다. Provider가 실제로 보고하지 않은 모델/effort/사용량은 추정하지 않는다. 출처와 검색/조회 이벤트는 사실 검증 완료를 의미하지 않는다.

초기 모델은 PoC의 `gpt-6.1-sol`, `claude-sonnet-5-5` 및 지원 effort를 참조한다. 실제 사용 시 계정·런타임에서 가용성을 검증한다. WebFetch 허용 범위는 초기 검증된 정책을 유지하며 임의로 확장하지 않는다.

## 6. 핵심 실행 흐름

```mermaid
sequenceDiagram
    participant U as 사용자 / 로컬 UI
    participant L as 로컬 API
    participant A as 일반 ChatGPT A
    participant S as Sites MCP / D1
    participant W as Mac Worker
    participant B as Provider B
    U->>L: 질문 원문·설정 등록
    L->>S: 소유자 등록 요청
    S-->>L: registration ID
    L-->>U: Chat용 메시지
    U->>A: 메시지 직접 전송
    Note over A: 독립 최초 답변 작성
    A->>S: crosscheck(등록 ID, 원문, 옵션, A 초안)
    Note over S: 소유권/등록 검증, 원자적 Job 생성
    W->>S: claim (HTTPS polling)
    S-->>W: 등록 원문·설정만 전달
    W->>B: 새 독립 요청
    B-->>W: 답변·근거·메타데이터
    W->>S: complete(동일 Job/실행 ID)
    Note over S: 결과 원자적 저장
    S-->>A: MCP 결과 반환
    Note over A: 근거 검토, 결론 유지 또는 수정
    A-->>U: 최종 답변 및 검증 상태
```

반환 유실 시 `get_crosscheck_result(test_question_id)`로 인증된 소유자가 동일 저장 결과를 조회한다. 최초 응답에서 Job ID를 받지 못해도 등록 ID로 복구한다. 후속 턴 복구와 동일 턴 자동 복구는 별개이며 후자는 보장하지 않는다.

## 7. Job 상태와 복구 정책

등록 상태는 `active → consumed` 또는 `expired`이다. 등록 소비와 Job 생성은 하나의 원자적 트랜잭션/배치로 처리한다. 실행 상태와 실행 결과, 전달 상태는 분리한다.

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> claimed: 원자적 청구
    queued --> expired: 수령 기한 초과
    queued --> cancelled: 취소
    claimed --> completed: 결과 원자적 저장
    claimed --> timed_out: 실행 기한 초과
    claimed --> cancelled: 취소 확정
```

- `completed`는 Provider 성공 또는 명시적 실패 결과가 저장된 상태다. 성공 여부는 별도 `outcome` (`b_complete` 또는 오류 코드)로 판정한다. 만료된 결과의 조회 여부는 `result_expires_at`으로 판단하고 실행 완료 사실을 덮어쓰지 않는다.
- `running`은 Worker의 실행 이벤트로 기록한다. D1의 실행 상태는 `claimed`로 유지해 중복 상태 전이를 줄인다.
- 전달 이벤트는 `provider_finished`, `result_committed`, `mcp_response_prepared`, `chat_receipt_observed`, `a_final_observed`, `request_closed` 등을 구분한다. 마지막 두 Chat 관측은 실제 도구 상세 또는 사용자 확인 등 근거가 있을 때만 기록한다. 서버 로그로 Chat 수신/최종 답변을 확정하지 않는다.
- 동일 등록 ID는 한 Job만 생성한다. 동일 실행 ID의 완료 제출은 재전송해도 새 추론을 발생시키지 않는다. 이미 저장된 결과는 덮어쓰지 않는다. 청구 이후 Worker 장애가 나면 자동 재청구·재추론하지 않는다. 제출 전 소실된 결과는 복구 불가로 표시한다.
- 취소 요청과 완료 제출은 조건부 원자적 갱신으로 경쟁을 해결한다. 완료가 먼저 확정된 결과는 연결 종료만으로 삭제하지 않는다. 취소가 먼저 확정되면 늦은 완료를 거절한다. 취소 요청을 로컬 Worker가 관측하면 실행 중인 I/O/자식 프로세스 중단을 시도하고 종료를 확인한다. Provider 서버의 실제 추론 중단은 별도 증거가 없으면 미확인이다.
- 큐가 비어 있을 때 polling을 제한한다. 첫 MVP에서는 로컬 Worker 동시 추론 1건으로 제한한다. 타임아웃은 단조 시계 기반 로컬 예산과 서버 기한으로 관리하고 다른 시스템 UTC를 뺀 값을 실제 경과 시간으로 사용하지 않는다.

## 8. 보안 및 데이터 수명

- 초기 개인용 제품은 등록 전용 자격 증명을 사전에 확인한 단일 소유자 ID에 서버 측에서 매핑하는 방식을 우선 설계한다. 등록, 실행, 결과 조회에 동일 소유권을 강제한다. 클라이언트가 보내는 임의 owner_id를 신뢰하지 않는다.
- Sites 진입점이 외부에서 조작한 인증 헤더를 제거하고 실제 호스트 신원을 설정한다는 전제는 운영 배포 전에 검증해야 한다. 이 조건을 확인하지 못하면 결과 조회를 공개하지 않고 fail closed한다. 등록 권한, Worker 제출 권한, Chat 조회 권한을 분리한다. 실험의 신원 헤더 비교만으로 실제 인증이 입증된 것은 아니다.
- OAuth 토큰과 Provider 프로필은 Mac에만 보관한다. 등록/Worker 토큰 및 암호화 키는 비밀 설정으로 관리하고 Git·일반 로그·UI에 노출하지 않는다. 정식 구현은 저장 암호화 키를 전송 인증 비밀과 분리한다. 기존 PoC의 암호화 및 권한 경계를 참조하고 키 변경·삭제 영향을 검증한다.
- 로컬 API는 loopback에 바인딩하고 UI와 같은 신뢰 경계에서 호출한다. 외부 Origin의 상태 변경 요청을 거절하고 토큰을 브라우저에 제공하지 않는다.
- 다음 값은 초기 구현용 정책안이며 플랫폼 보존·사용량 검증 후 조정한다. 등록 TTL 15분, 청구 대기 12초, B 실행 최대 90초, 반환 여유 15초(기존 PoC 예산 참고). 이 값은 일반 Chat의 공식 대기 한도가 아니다.
- 결과 본문 TTL은 저장 후 **10분**, 클라우드 최소 메타데이터 TTL은 종료 후 **24시간**을 제안한다. 실험의 60초와는 구분한다. 등록 ID와 Job 연결 정보는 결과 조회 기간 동안 유지한다. 결과/질문을 읽을 때 만료를 검사하고, 사용하지 않는 입력을 즉시 제거한다.
- 트래픽이 없는 상태에서도 만료 데이터가 정리되도록 지원되는 예약 삭제 경로를 검증한다. 플랫폼에서 지원하지 않는 경우 대안을 설계하거나 미완료로 명시한다. DB 행의 암호문 제거와 백업/복제본의 실제 삭제는 별개다.
- 로컬 이력은 P1에서 비민감 메타데이터만 기본 저장한다. 질문/답변 원문은 사용자 선택 없이 장기 보존하지 않는다. 보존 기간 및 삭제 UI는 P1 설계에서 확정한다.
- 초기에는 비민감 질문만 사용한다. 추가 유료 크레딧 OFF 여부를 사용자에게 확인하며 플래그만으로 계정의 실제 과금 설정을 강제했다고 주장하지 않는다.

## 9. 테스트 및 구현 순서

| 단계 | 직접 구현 대상 | 완료 기준 |
|---|---|---|
| 1 | Domain 계약 및 오류 모델 | 유효/무효 입력, Unicode·바이트 길이, 타입·상태 계약 테스트 |
| 2 | Provider Port, Mock, Orchestrator | 선택, 오류 매핑, 독립성, timeout/취소 단위 테스트 |
| 3 | GPT·Claude 어댑터 | SSE/SDK 가상 이벤트 및 공식 인증 경계 테스트, 실제 호출은 승인 시만 |
| 4 | Queue client 및 Worker | 청구·실행·제출, 중복 제출, 종료·장애 처리 통합 테스트 |
| 5 | FastAPI 로컬 관리 API + Sites 계약 | 등록/변조 거절, 최소 E2E, 기존 운영 PoC와 분리된 정식 경로 |
| 6 | 복구·보안·TTL·취소 | 저장 후 재조회, 미인증/타 소유자 차단, 만료/유휴 정리, 취소 경쟁 테스트 |
| 7 | P1 PostgreSQL 및 UI | 비민감 이력, 메시지 복사, 설치·실행 편의성 |

Week 1은 1–5의 핵심 수직 통합을 목표로 하고 Week 2에는 남은 P0와 P1을 진행한다. 12문항 품질 실측은 MVP 완성 이후로 보류한다. P2는 시간과 업무 활용성에 따라 선택한다. 신규 구현의 테스트는 기존 PoC의 성공 횟수와 구분한다. 실측 E2E의 성공은 실제 일반 Chat 수신과 최종 비교 검증이 확인되어야 인정한다.

## 10. 다음 설계 작업 및 Codex 공유 지침

다음 단계는 디렉터리 구조, 파일별 구현 경계, 최초 개발 작업 및 `AGENTS.md` 확정이다. 기존 루트의 `README.md`, `pyproject.toml`, `app/main.py`에는 이전 프로젝트명 OpsPilot이 남아 있다. 개발 환경 정리 단계에서 CrossCheck AI로 일관되게 변경하고 기존 `/health` 테스트를 유지한다. 기존 `poc/` 및 `docs/evaluation/` 기록은 보존한다. 현재 운영 Sites를 신규 설계로 자동 배포하지 않는다.

Codex는 본 문서와 REQUIREMENTS.md를 기준으로 요청받은 검토·테스트·문서 보조만 수행한다. 핵심 모듈 일괄 구현, 인증 우회, 추가 유료 호출, 운영 배포, 무단 의존성 추가는 금지한다. 정책안의 값이나 외부 계약을 바꾸려면 이유와 영향을 먼저 공유한다.

### 설계 근거

- [PoC 종료 보고서](../poc/POC_FINAL_REPORT.md)
- [기존 Sites 실행·제약](../poc/SITES.md)
- [응답 유실 복구 실험](../poc/experiments/response-recovery/README.md)
- [추가 검증 종합 보고서](evaluation/additional/README.md)

현재 저장소에 구현된 사실과 위 정식 설계 제안을 구분한다. 실험 결과는 구현 방향의 근거이며 정식 코드의 운영 안정성 또는 정확도 향상에 대한 보증이 아니다.
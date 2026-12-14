# 응답 유실 복구 실험

기준 커밋은 [991489a](https://github.com/SikPang/AX-CrossCheck/commit/991489a)예요. 기존 Sites Worker 코드를 두 환경에서 실행했어요. 기준 환경은 저장소의 코드를 직접 로딩하고, 후보 환경은 같은 코드를 임시 디렉터리에 복사해 [실험 패치](candidate.patch)를 적용했어요. 운영 배포, 기존 Worker 코드 수정 또는 D1 스키마 변경 없이 실행했어요.

## 기존 큐에서 유실되는 경로

1. `/worker/complete`는 청구된 Job을 `completed`로 원자적으로 갱신하고 결과를 AES-GCM으로 암호화해 저장해요. 같은 실행 ID로 제출 확인 응답을 재시도하면 `already_completed`가 돌아와요.
2. `waitForResult()`는 결과가 준비되면 DB의 `payload`를 먼저 NULL로 만들고, 메모리에 읽어 둔 결과를 복호화해 반환해요. 반환 이후 전송이 유실돼도 원본은 이미 삭제된 상태예요. 취소 신호를 기다리는 쪽이 먼저 처리하면 `discard()`가 완료된 결과 또한 지우고 `result_status`를 `request_closed`로 기록해요.
3. 같은 등록 ID의 재호출은 `test_question_already_used`와 기존 Job ID를 반환해요. 새 추론을 만들지 않지만 기존 결과를 읽는 도구가 없어요. [큐 코드](../../sites-mcp/worker/jobs.js) · [MCP 응답 라우팅](../../sites-mcp/worker/index.js)

기존 PoC에서 GPT의 서버 완료 및 MCP 반환이 관측된 뒤 Chat 응답이 중단됐어요. 실제 중단 원인은 미확인이에요. 아래 실험은 가능한 유실 지점 두 곳을 따로 만들어 서버 측 복구 조건을 확인해요. [PoC 종료 보고서](../../POC_FINAL_REPORT.md)

## 재현 환경

저장소 루트에서 Node.js 26, Python 3, Git으로 실행해요. 외부 요청, 실계정 인증, 실제 Provider 호출을 발생시키지 않아요.

```sh
node --test poc/experiments/response-recovery/recovery.test.mjs
node --test poc/sites-mcp/test.mjs
python3 -B -m unittest discover -s poc/sites-mcp -p 'test_*.py'
```

테스트는 임시 파일 SQLite에 기존 마이그레이션을 적용하고 D1의 `prepare`·`batch`를 로컬 어댑터로 연결해요. 원래 Python Local Worker의 폴링, 실행 ID 생성, 제출 재시도는 별도 프로세스에서 그대로 실행해요. Worker의 네트워크와 모델 호출만 파이프 및 Mock으로 바꿨어요. Mock으로 전달되는 질문·빈 컨텍스트와 A 초안의 제외 여부를 각 실행에서 확인했어요.

후보에서는 Job을 만든 요청의 호스트 신원에 소유자를 묶어 결과를 보관해요. 기존에 발급된 등록 ID로 `get_crosscheck_result`를 호출하면 사용자가 응답에서 Job ID를 받지 못한 경우에도 원래 Job과 실행 ID를 찾을 수 있어요. TTL 60초는 **실험값**이며, 결과 저장 시점부터 계산해요. Worker 완료 전 끊김 처리와 기존 Job 청구 규칙을 그대로 사용했어요.

## 측정 결과

| 비교 | 유실 또는 경계 조건 | 관측값 |
| --- | --- | --- |
| 기준 | 서버가 MCP 응답을 구성한 뒤 가상 클라이언트가 응답을 버림 | 응답 구성 1회. DB 본문 NULL. 동시 중복 요청 2회가 모두 기존 Job ID를 반환. 조회 도구 없음. Mock B 1회. |
| 후보 | 동일한 응답 유실 | 동시 조회 2회가 원래 B 본문·Job ID·실행 ID를 반환. 동시 중복 실행 요청 2회에서도 Job 1건, Mock B 1회. 읽은 뒤에도 암호문 보존. |
| 기준 | 결과 저장 직후 MCP 요청 취소. Worker에 완료 확인 응답도 유실 | 최초 완료와 `already_completed` 각 1회. 두 제출의 본문과 실행 ID가 동일. 종료된 Worker를 새 프로세스로 시작하고 SQLite를 닫았다가 열어도 본문 NULL, `request_closed`. Mock B 1회. |
| 후보 | 동일한 저장 직후 취소 및 Worker 확인 응답 유실 | 동일한 제출 2회, Mock B 1회. 새 Worker 프로세스 및 DB 재연결 이후 원래 Job과 실행 ID의 결과를 조회. 원래 MCP 호출은 `request_closed`. |
| 후보 | 비인증·다른 사용자 접근, TTL 경계 | 신원 없음은 `chat_user_required`, 다른 사용자는 없는 등록과 동일한 `job_not_found`. TTL 1ms 전 복구 성공, TTL 경계에서 `result_expired` 및 암호문 삭제. 메타데이터 정리 시점 이후에는 Job도 조회되지 않음. Mock B 1회. |
| 후보 | Mock B가 끝난 직후 Worker가 제출 전에 종료 | 신규 프로세스가 기존 Job을 재청구하지 않음. 제출 0회, 복구 본문 없음, Mock B 1회. 취소 전 `claimed`, 취소 후 `worker_timeout`. |

여섯 시나리오를 각 1회 실행한 결과예요. 실제 Provider 호출은 **0건**이에요. 통합 실행에서 기존 Sites Node 테스트 19개와 신규 6개, 기존 Sites Python 테스트 22개가 통과했어요. 위의 횟수는 시나리오의 동작 검증에만 사용해요.

## 검증 경계

- 테스트에서 응답 유실은 반환 객체 폐기와 요청 취소 신호로 재현했어요. 실제 HTTP·Sites·D1·Chat 전송과 호스트 로그인은 실행하지 않았어요. 인증 검사는 이미 플랫폼이 설정해 준다고 가정한 신원 헤더의 소유자 비교까지 확인했어요. 신뢰된 진입점에서 외부 헤더를 제거하고 플랫폼 신원으로 다시 설정하는지는 배포 전 별도 검증이 필요해요. 소유자는 Job 생성 시 정해져요. 여러 사용자가 등록하는 제품에서는 등록 단계부터 소유자를 묶는 조건이 추가로 필요해요.
- 만료 경계는 제어한 서버 시계로 확인했어요. 유휴 상태에서는 만료 시 자동 물리 삭제가 일어나지 않고 후속 요청이 정리를 실행해요. SQLite 행의 암호문 제거만 확인했어요. 운영 D1 백업·복제·저장 매체에서의 삭제 시점은 미확인이에요.
- 결과를 **커밋한 뒤**에 발생한 전달 유실은 복구됐어요. 추론이 끝났더라도 Worker가 제출하지 못했거나 커밋 전에 종료되면 복구할 결과가 없어요. 이 실험 경로에서의 중복 실행 방지는 기존 단일 청구 규칙에 따른 동작이에요.
- PoC MCP는 JSON-RPC 응답을 직접 반환해요. 연동된 일반 Chat이 끊긴 세션에서 재호출을 수행하는지, 같은 턴에서 기존 결과를 다시 연결할 수 있는지는 확인하지 않았어요. MCP의 선택적 SSE 재개와 애플리케이션의 별도 결과 조회는 서로 다른 동작이에요. [MCP Streamable HTTP 전송 사양](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

# PoC 1 · ChatGPT 구독 기반 Responses API

Python 3.12와 `uv`가 필요해요. 저장소 루트에서 실행해요. 명령에 필요한 Python 의존성은 CLI 스크립트에 선언돼 있어요.

```sh
uv run --script poc/siwc_probe.py login
uv run --script poc/siwc_probe.py models
uv run --script poc/siwc_probe.py run --plan-credits-disabled
```

1. `login`이 기본 브라우저를 열면 사용할 개인 ChatGPT 계정으로 로그인하고 구독 사용에 동의해요. 터미널에서 `chatgpt.tokens.use.direct`를 확인해요. 이전에 동의를 건너뛰었다면 `login --reconsent`를 실행해요.
2. `models`로 해당 계정에 표시되는 모델을 조회해요. `run`은 목록의 첫 표시 모델을 사용해요. `--model <slug>`로 목록에 있는 모델을 선택할 수 있어요.
3. `run`을 실행하기 전에 ChatGPT 설정 → 사용량에서 **포함 사용량 소진 후 앱의 크레딧 사용이 꺼져 있는지** 확인해요. `--plan-credits-disabled`는 이 확인을 CLI에 전달해요. CLI는 계정 설정을 조회하거나 변경하지 않아요. [ChatGPT 앱 사용량과 크레딧](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)
4. `run`은 “Python의 asyncio가 무엇인지 한 문장으로 설명해 줘.”를 한 번 보내요. `response.completed`와 조합된 답변 텍스트가 표시되면 실제 응답을 확인한 거예요. 사용량 반영은 ChatGPT 설정 → 사용량에서 따로 확인해요.

`siwc_auth.py`가 동적 클라이언트 등록, 브라우저 콜백, ID 토큰 검증과 로컬 세션을 관리해요. `state`는 콜백을 시작한 로그인과 연결하고, PKCE는 코드 발급 시 전송한 SHA-256 challenge를 코드 교환 시 원래 verifier로 증명해요. `nonce`는 ID 토큰을 동일한 로그인 시도에 묶어요. 토큰은 `~/.config/crosscheck-ai/siwc-poc/`에 저장해요. 디렉터리는 `0700`, 프로필 파일은 `0600`이며 갱신 시 새 토큰 쌍으로 원자적으로 교체해요. 이 PoC는 Unix 계열 로컬 환경의 단일 프로필을 사용해요. 사용을 끝내면 `uv run --script poc/siwc_probe.py logout`으로 세션 폐기를 시도하고 로컬 토큰을 정리할 수 있어요. [등록 및 로그인](https://developers.openai.com/siwc/token-sharing-open-source/sign-in) · [계정과 세션 관리](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)

`siwc_probe.py`가 OAuth 액세스 토큰으로 공개 Responses API를 `stream: true`, `store: false`로 호출해요. SSE `output_text.delta`를 모으고, `response.completed` 전에 실패·미완료·연결 종료가 발생하면 오류로 처리해요. 인증 및 사용량 제한은 HTTP/SSE 오류 코드로 표시하고 모델 호출을 자동 재시도하지 않아요. [모델 조회 및 추론](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference) · [오류와 복구](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery)

### 2026-12-12 실검증

실계정에서 동적 등록, 콜백, ID 토큰 검증, 구독 사용 권한, access/refresh token 로컬 저장과 소유자 전용 권한을 확인했어요. 표시 모델 9개를 조회했고, GPT-6.1 Sol로 고정 질문을 보내 한글 답변과 `response.completed`를 받았어요. 사용자가 앱 크레딧 사용이 꺼져 있고 잔액이 0이라고 확인했어요. 계정 사용량 화면의 호출 반영은 확인하지 못했어요. 토큰 만료 후의 갱신과 사용량 제한 처리, 비정상 종료는 가상 응답으로 검사했어요.

### 계정 없이 테스트

```sh
uv run --no-project --python 3.12 --with 'httpx>=0.28,<1' \
  --with 'PyJWT[crypto]>=2.10.1,<3' python -m unittest discover -s poc -v
```

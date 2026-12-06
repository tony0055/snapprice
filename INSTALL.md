# 개인 AI 비서용 쇼핑 리서치 설치

Python 3.11 이상에서 **이 소스 폴더**를 설치한다. 공개 패키지 저장소에 게시했다는 뜻이 아니며 아래 명령은 로컬 소스만 가리킨다. Python 3.13에서 wheel 설치와 실행을 검증한다.

```bash
cd <이 프로젝트 폴더>  # pyproject.toml이 있는 곳
python3.13 -m venv .venv-toolkit
.venv-toolkit/bin/python -m pip install '.[agent,web]'
.venv-toolkit/bin/snapprice capabilities
.venv-toolkit/bin/snapprice decide --input skills/snapprice/examples/product.json
cat skills/snapprice/examples/service.json | .venv-toolkit/bin/snapprice decide
```

CLI만 필요하면 `pip install .`, MCP까지면 `pip install '.[agent]'`로 줄일 수 있다. `web` extra는 기존 소스의 `app.py` 실행 의존성을 설치한다. wheel은 로컬 판단 CLI·MCP·스킬·스키마를 포함하며 웹 앱·templates·static은 배포하지 않는다. 웹 앱은 소스에서 기존 README대로 실행한다. `snapprice web` 명령은 없다. editable 설치 대신 위의 일반 설치를 사용한다. 소스 수정 후 같은 설치 명령을 다시 실행한다.

상품 예시는 water-6 두 묶음, 12개, 8,000원으로 계산된다. 서비스 예시는 접근성 미확인으로 needs_verification이다. 모두 명시적인 가상 예시다. 실제 자료는 example을 제거하고 출처·관측 시각을 그대로 보낸다.

`decide`는 기본 stdin, `--input FILE` 또는 `--input -`를 받는다. stdout에는 JSON 객체 하나만 출력하며 성공 0, 잘못된 입력·파일·크기 오류는 2로 종료한다. 입력은 256KiB 이하여야 하고 중복 키, NaN/Infinity, 누락 필수 필드는 거절한다. 오류에 입력 원문·내부 예외·키를 출력하지 않는다. 로컬은 mode=supplied만 지원하고 검색 요청은 unsupported_mode다.

## MCP stdio

```bash
.venv-toolkit/bin/snapprice mcp
```

이는 사람이 입력하는 터미널이 아니라 MCP 클라이언트가 시작하는 stdio 프로세스다. HTTP 서버·토큰·검색 제공자 키 없이 동작한다. `.env`를 읽지 않으며 제공된 링크를 열지 않고 판단을 저장하거나 telemetry를 보내지 않는다. tools/list는 snapprice_capabilities와 snapprice_decide를 제공한다. 요청은 예시 JSON의 최상위 객체이며 응답은 기존 `{status,data}` 봉투와 structuredContent다. 로컬에는 멱등성 저장소가 없으므로 idempotency_key를 넣지 않는다.

Claude Code 등 로컬 stdio MCP 클라이언트 설정 예시:

```json
{
  "mcpServers": {
    "snapprice": {
      "command": "/absolute/path/to/project/.venv-toolkit/bin/snapprice",
      "args": ["mcp"]
    }
  }
}
```

Codex의 로컬 MCP 설정 예시:

```toml
[mcp_servers.snapprice]
command = "/absolute/path/to/project/.venv-toolkit/bin/snapprice"
args = ["mcp"]
```

위 경로를 자신의 설치 경로로 바꾼다. 클라이언트 설정 파일은 자동 수정하지 않는다. 클라이언트별 실제 연결은 그 클라이언트에서 별도로 확인한다. ChatGPT의 클라우드 원격 커넥터는 로컬 stdio를 직접 실행하지 못한다. 원격 HTTPS MCP 엔드포인트와 해당 클라이언트의 인증/OAuth 계약을 따르는 별도 호스팅이 필요하며 이 로컬 설치는 이를 제공하지 않는다. GPT 기반 로컬 에이전트는 CLI 또는 stdio MCP를 사용할 수 있다.

## 웹 스튜디오와 같은 리서치 연결

상품 찾기·후기 조사·후속 비교는 실행 중인 SnapPrice 서버에 연결한다. 현재 기본 도구 구성은 k-skill 쿠팡 상품 검색(고정 공개 프록시), YouTube 후기 영상 메타데이터 검색(`YOUTUBE_API_KEY`), Gemini 텍스트 계획·근거 요약(`GEMINI_API_KEY`)이다. 서버는 유료 Google Search grounding 도구를 호출하지 않는다. API 제공자의 사용 조건·한도는 별도로 적용되며 무료 사용을 영구 보장하지 않는다. 네이버 연결은 기본 설치 요건이 아니다. 서버 제공자 설정과 실행은 README/API.md를 따른다.

쿠팡 검색 연결의 원 인터페이스는 [k-skill 상품 검색 문서](https://github.com/NomaDamas/k-skill/blob/main/docs/features/coupang-product-search.md)에 있다. 반환 상품에는 제휴 링크가 포함되므로 보고서의 `affiliate_disclosure`와 각 링크의 `affiliate` 표시를 최종 답변에도 보존한다. YouTube는 영상 제목·설명·채널·게시일을 찾는 도구이며 영상·자막을 시청하거나 분석했다고 표현하지 않는다. Gemini 요약은 확보된 자료만 정리한다. 설치된 CLI가 다음 환경을 상속하도록 클라이언트를 설정한다. 토큰은 자신의 서버에서 발급한 값을 사용하고 저장소나 대화에 올리지 않는다.

```bash
export SNAPPRICE_BASE_URL=http://127.0.0.1:5001
export SNAPPRICE_AGENT_TOKEN='<서버의 에이전트 토큰>'
.venv-toolkit/bin/snapprice mcp --backend http
```

위 MCP 설정 예시의 `args`를 `["mcp", "--backend", "http"]`로 바꾸고 같은 환경 변수를 MCP 프로세스에 전달한다. localhost 외 서버는 HTTPS가 필요하다. 클라이언트 설정을 자동 수정하지 않는다. 기존 `python mcp_server.py`도 같은 HTTP bridge다.

| 도구 | 입력과 결과 |
| --- | --- |
| `snapprice_research_providers` | `{}` → 서버 제공자 설정 상태. 설정됨이 실제 호출 성공은 아니다. |
| `snapprice_research_start` | `query`, `workflow`(discover/reviews/compare), 선택 `budget_krw`, `priorities`, `parent_run_id` → 비동기 실행 `data.run_id`와 단계 |
| `snapprice_research_status` | `run_id` → queued/running/completed/failed, 단계, 완료 보고서와 출처 |

리서치의 도구 입력은 최상위 객체다. 예를 들어 `{"query":"통학용 무선 헤드폰 후보를 찾아줘", "workflow":"discover", "budget_krw":150000, "priorities":"장시간 착용감과 소음 차단"}`를 start에 보낸다. 반환된 ID로 status를 2~5초 간격, 최대 12번 조회하고 실행 중이면 ID를 보존해 이어서 확인한다. follow-up은 `parent_run_id`에 이전 ID를 넣어 새 실행을 시작한다. 예를 들어 “그중 가벼운 두 제품 비교”라면 `query`에 앞 보고서의 실제 제품명 둘과 요청을 넣고 `workflow="compare"`, 동일 예산, 이어지는 선호를 전달한다. 구체적인 대화 예시는 배포 스킬에 있다. 리서치 요청에는 `idempotency_key`가 없으므로 같은 요청을 무작정 재전송하지 않는다.

HTTP 모드는 기존 `snapprice_decide`와 `snapprice_capabilities`도 유지한다. 기본 로컬 모드는 두 로컬 도구만 광고하고 리서치 직접 호출에는 `unsupported_backend`와 연결 방법을 반환한다. 리서치의 사용자 조건과 출처는 서버 및 설정된 검색·모델 제공자에 전송되고 서버 실행 이력에 저장된다. Bearer 사용자와 웹 브라우저 세션의 실행 이력은 분리되므로 웹의 개인 이력이 토큰에 자동으로 합쳐지지 않는다. 서버 키가 없거나 호출에 실패하면 그 상태를 그대로 보여준다. 자동 결제나 구매는 지원하지 않는다. 보안·보관 계약은 API.md를 따른다.

## 구매 스킬

소스의 `skills/snapprice/` 전체를 사용할 프로젝트의 `.agents/skills/snapprice/`(Codex), 또는 `.claude/skills/snapprice/`(Claude Code)에 복사한다. 두 경로를 모두 쓰는 프로젝트에서는 한쪽에 저장하고 기존 프로젝트 규칙대로 연결한다. 전역 설치는 필요하지 않다. 기존 동명 스킬이 있으면 덮어쓰기 전에 내용을 비교한다.

wheel 안의 스킬 위치는 다음으로 확인한다.

```bash
.venv-toolkit/bin/python -c 'import snapprice; from pathlib import Path; print(Path(snapprice.__file__).parent / "skill")'
```

스킬은 현재 대화의 맥락을 리서치 도구에 전달하고, 진행 상태와 출처를 확인하며, 필요하면 확보된 후보를 로컬 엔진으로 비교하는 절차다. 검색·모델 API 키나 사용료는 포함하지 않는다. HTTP 리서치는 서버의 제공자를 사용하고 로컬 판단 런타임은 외부 LLM을 호출하지 않는다. 후보 자료와 도구 결과는 연결한 비서의 대화에 전달될 수 있으므로 그 비서의 데이터 취급 설정을 따른다.

## 배포 파일 만들기

```bash
.venv-toolkit/bin/python -m pip wheel --no-deps . --wheel-dir dist
```

wheel은 원본 agent_engine/agent_contract와 파서 모듈을 전용 `snapprice._core` 네임스페이스에 담는다. 빌드 시 내부 import 경로만 상대 경로로 바꾸고 계산 소스는 하나를 유지한다. 글로벌 app/storage 모듈을 설치하지 않는다. 이 작업은 라이선스 부여·공개 게시·상용 클라이언트 인증을 결정하지 않는다.

## 기존 수집 결과 가져오기

k-skill Naver/Coupang 수집 결과를 이미 갖고 있다면 새 검색 없이 로컬 요청으로 변환한다. 이 도구가 k-skill을 설치하거나 호출하지는 않는다.

```bash
.venv-toolkit/bin/snapprice import --source kskill-naver --target '라면' --input candidates.json --quantity 5 --budget 10000 > request.json
.venv-toolkit/bin/snapprice decide --input request.json
```

Coupang은 `--source kskill-coupang`을 선택한다. 성공 stdout은 엔진 요청 JSON 하나이며 경고·제외 행 요약은 stderr에 출력한다. 실패는 종료 코드 2이고 stdout은 비운다. 의미를 확인하지 못한 배송비·수량은 미확인으로 남으므로 경고를 읽고 판단 결과의 확인 질문을 따른다. 어댑터는 출처를 supplied/caller_asserted로 유지한다.

## 웹에서 스킬 받기

소스 웹 앱의 `/static/downloads/snapprice-skill.zip`은 구매 스킬과 예시만 담는다. ZIP을 프로젝트 `.agents/skills/` 또는 `.claude/skills/` 아래에 풀면 `snapprice/SKILL.md`가 생긴다. 기존 동명 폴더가 있으면 먼저 비교한다. **ZIP은 Python 엔진 설치 파일이 아니다.** 위 소스 설치와 MCP/CLI 연결도 필요하다.

허용 목록의 세 파일만 포함하는 ZIP을 재현하려면 소스 폴더에서 `python build_skill_zip.py`를 실행한다. 타임스탬프와 파일 권한을 고정해 같은 내용은 같은 ZIP이 된다. 비밀값·.env·사용자 후보 데이터는 포함하지 않는다.

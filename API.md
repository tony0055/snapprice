# API · 쇼핑 리서치와 보조 조건 비교

웹 `/api/research`와 Bearer `/api/v1/research`는 같은 비동기 조사 서비스를 사용합니다. 리서치의 실행·보관 계약은 아래 첫 절이 정본입니다. 기존 사람용 `/api/decisions`, 기계용 `/api/v1/decisions`, MCP의 `snapprice_decide`는 같은 판단 엔진을 사용합니다. HTTP 앱 버전 `5.0.0`, `schema_version=1.0`, `policy_version=kr-purchase-1`은 서로 다른 버전입니다. 요청·응답 필드는 [요청 스키마](schemas/decision-request.schema.json)와 [응답 패킷 스키마](schemas/decision-response.schema.json)가 정의하며 런타임의 추가 의미 검사는 `agent_contract.py`가 수행합니다.

## 리서치 API

웹은 익명 세션 쿠키를 사용하고 POST/DELETE에 bootstrap에서 받은 `X-CSRF-Token`이 필요합니다. `/api/v1/research`는 `Authorization: Bearer <token>`을 사용합니다. 소유자가 다른 실행은 404이며 웹과 에이전트 이력은 자동으로 합쳐지지 않습니다.

| 메서드와 경로 | 결과 |
| --- | --- |
| GET `/api/research/providers` 또는 `/api/v1/research/providers` | `data.providers[]`에 id, configured, status, capabilities, verified, 최근 호출 결과. configured는 키/기능 설정 감지이며 실제 성공은 별도. `data.run_mode`는 `background`(컨테이너) 또는 `inline`(Vercel) |
| POST `/api/research/runs` 또는 `/api/v1/research/runs` | 202, `data`가 실행 객체. `background`에서는 `run_id`, queued 상태, 진행 단계를 바로 반환하고, `inline`에서는 조사를 마친 completed 또는 failed 실행을 반환 |
| GET 같은 `/runs` | `data.runs`에 소유자의 최근 실행 목록 |
| GET 같은 `/runs?view=summary` | `run_id`, `parent_run_id`, `query`, `workflow`, `status`, `created_at`, `updated_at`만 반환 |
| GET 같은 `/runs/<run_id>` | 200, 실행 객체와 현재 단계·완료 보고서 또는 오류 |
| GET 같은 `/runs/<run_id>/comparison-draft` | 완료된 조사의 상품만 계산용 초안으로 반환. 다른 소유자·없는 기록은 404, 미완료는 409 |
| DELETE 같은 `/runs/<run_id>` | 완료/실패 실행 삭제. 진행 중이면 409 `run_active` |

조사 요청은 JSON 16KiB 이하예요. `query`는 1~1000자이고 `workflow`는 `discover`, `reviews`, `compare` 중 하나예요. 생략하면 `discover`예요. `priorities`는 최대 1000자, `parent_run_id`는 최대 64자예요. `budget_krw`는 `null` 또는 0~100,000,000원 정수예요. 알 수 없는 키·중복 키·제어문자·NaN·Infinity·정수 대신 bool은 받지 않아요. 예산 0을 지정하면 상한을 두지 않아요. 예산을 생략하면 질문의 금액이나 이전 조사의 상한을 확인해요. `query_plan.budget_origin`에서 적용한 기준을 볼 수 있어요.

```json
{"query":"통학용 무선 헤드폰을 찾아줘","workflow":"discover","budget_krw":150000,"priorities":"가벼운 무게와 휴대성"}
```

후속 비교는 완료된 동일 소유자의 run_id를 parent_run_id에 넣고 실제 후보명과 바뀐 조건을 query에 보냅니다. 존재하지 않는 부모는 404 `not_found`, 미완료 부모는 409 `parent_not_ready`입니다. 리서치는 Idempotency-Key 재생을 제공하지 않으므로 타임아웃 뒤 같은 POST를 무작정 재전송하지 말고 이력을 확인합니다.

`scope`를 생략하거나 `fresh`로 보내면 새로 조사해요. `parent_snapshot`은 같은 소유자가 이미 저장한 상품 후보에만 조건을 적용해요. `parent_run_id`가 필요하고 `workflow`는 `discover` 또는 `compare`여야 해요. 저장된 상품 관측이 없으면 409 `no_snapshot_candidates`예요. 모델·쇼핑·후기 제공자를 호출하지 않으며 원래 관측 시각은 바꾸지 않아요.

```json
{"query":"이 후보에서 5만원 이하만","workflow":"compare","scope":"parent_snapshot","parent_run_id":"saved-run","budget_krw":50000}
```

새 보고서의 `report_version`은 2예요. `outcome`은 `usable`, `partial`, `empty`, `unavailable` 중 하나예요. 일부 검색이 실패하고 나머지가 비어 있으면 `partial=true`, `empty=true`예요. 어느 검색도 성공하지 못했다면 `unavailable`, `empty=false`이며 실제로 후보가 없는지는 알 수 없어요. `findings[].source_ids`로 근거를 찾아요. 옛 보고서에 이 필드가 없어도 관측 시각이나 근거를 새로 만들어 넣지 않아요.

계산용 초안의 `offers`에는 선택한 옵션의 표시가와 묶음 수량, `shipping`, `observed_at`, `source_ids`, `requires_input`이 들어 있어요. `required_quantity`는 묶음 수량이 아니라 필요한 개수예요. 계산기 범위를 벗어난 예산이나 모르는 수량은 직접 입력해요. 초안 조회는 구매나 계산 저장을 실행하지 않아요.

### 판매처 선택과 출처 읽기

`GET /api/research/providers`에서 `site_preferences:true`를 받으면 웹 조사에 `sites`를 넣을 수 있어요. `add`에는 판매처 ID, 공개 도메인 또는 HTTPS 상품 주소를 최대 20개, `exclude`에는 판매처 ID나 도메인을 최대 40개 넣어요. 아래처럼 `value`가 있는 항목도 받아요. 주소는 `value`에서 확인하고 `host`나 `kind`는 신뢰하지 않아요. 제외가 추가보다 우선해요. 잘못된 주소는 실행을 만들기 전에 400을 반환해요.

```json
{"query":"헤드폰을 찾아줘","sites":{"add":[{"kind":"domain","host":"enuri.com","value":"enuri.com"}],"exclude":["coupang"]}}
```

새 웹 조사에 보낸 설정은 내 세션에만 저장돼요. 생략하면 저장한 설정을 쓰고, `PUT /api/handlus/sites`에 `{"include":[],"exclude":[]}`를 보내면 지워요. Bearer 조사에는 `sites`를 넣지 않아요. `parent_snapshot`은 판매처를 다시 읽거나 설정을 바꾸지 않아요.

연결된 브라우저가 있으면 상품은 그 브라우저에서 먼저 찾아요. `discover` 단계의 `sites`에서 판매처별 진행 상태를 볼 수 있어요. 보고서의 `sites[]`는 `site`, `label`, `origin`, `state`, `listings`, `retrieved_via`를 담아요. `listings`에는 확인했지만 제외한 상품도 들어가요. `needs_user_action`이면 해당 판매처를 브라우저에서 직접 확인해 주세요. 다른 판매처에서 확인한 자료는 남아요.

`retrieval_mode`는 보고서가 쓴 경로예요. `user_browser`는 내 브라우저, `server`는 서버, `mixed`는 두 경로에서 자료를 읽었다는 뜻이에요. 개별 출처의 `retrieved_via`로 어느 쪽에서 읽었는지 알 수 있어요. `model_groups[].candidate_ids`는 모델 코드와 확인한 옵션이 같은 다른 판매처의 후보들이에요. `tokens`에서 일치한 표기를 볼 수 있어요. 가격이나 배송비는 합치지 않아요.

웹 문서를 읽으면 `reviews` 단계에 `web_page` 출처가 생겨요. `quotes`는 원문에서 읽은 표현이고, 그 자체로 제품의 성능을 뜻하지 않아요. 조건을 판단한 경우 `condition_cells[].source_ids`에서 원문 주소와 인용문을 찾아볼 수 있어요. 같은 판매처의 같은 옵션이 여러 검색에 나와도 `source_counts`에는 한 번만 들어가요. `canonical_source_id`가 있는 주소는 같은 자료로 가는 다른 링크예요. `request_charges`는 해당 조사에 허용한 외부 요청 수예요. 저장한 후보만 좁히면 0이에요.

### 브라우저에서 읽은 상품 평가

`POST /api/listings/evaluate`는 웹 세션·같은 출처·CSRF를, `POST /api/v1/listings/evaluate`는 Bearer 인증을 사용해요. 256KiB 이내의 JSON만 받아요. `query`는 최대 1000자이고 `criteria`는 최대 10개, 각 200자예요. 둘 중 하나는 필요해요. `budget_krw`는 조사 입력과 같은 범위예요. `listings`는 1~20개이고 같은 URL과 옵션 쌍은 두 번 보낼 수 없어요.

```json
{"query":"생수 묶음","budget_krw":10000,"listings":[{"title":"생수 2L × 6병","url":"https://shop.example.com/products/water","price_krw":3000,"option":"2L","shipping_text":"무료배송","specs":[],"review_quotes":[]}]}
```

상품별 필수 값은 `title`과 인증정보 없는 공개 `url`이에요. `price_krw`는 1~100,000,000원 정수 또는 `null`이에요. `specs`와 `review_quotes`는 원문을 최대 네 줄씩 받아요. 선택한 `observed_at`은 UTC RFC3339예요. 배송비는 적용 범위와 금액이 명시된 경우만 사용해요. 예시의 “무료배송”만으로는 `fee_krw=0`이 되지 않아요. URL·후기는 입력 자료일 뿐 서버가 페이지를 열거나 모델에 보내지 않아요. 응답은 `assurance:"caller_asserted"`로 표시하고, 후보·제외 사유·조건별 근거·배송 확인 항목을 반환해요. 조사 기록을 만들지 않아요.

상태는 queued/running/completed/failed입니다. stages에는 plan/discover/reviews/synthesize와 각각 pending/running/completed/failed/skipped가 있습니다. completed라도 `report.partial=true`이면 일부 제공자가 실패했습니다. report에는 summary, candidates, sources, uncertainties, follow_up_questions, provider_errors, query_plan, effective_budget_krw와 선택 affiliate_disclosure가 있습니다. 후보·출처의 `evidence_kind`와 `affiliate`를 보존합니다. YouTube는 메타데이터 검색이며 영상 내용 분석이 아닙니다.

새 조사는 `/providers`에서 해당 `workflow`를 지원하는 연결을 사용해요. Gemini는 설정된 경우 검색어를 정리하고 확보된 근거를 고르는 역할만 해요. 제공자가 없으면 실행을 만들지 않고 503 `provider_unavailable`을 반환해요. 모두 실패하면 실행 상태는 `failed`예요. 일부만 실패하면 확인한 자료와 오류를 함께 보여줘요.

리서치 HTTP MCP 도구는 `snapprice_research_providers({})`, `snapprice_research_start(위 입력)`, `snapprice_research_status({run_id})`입니다. 2~5초 간격으로 최대 12번 조회하고 계속 running이면 실행 ID로 나중에 이어서 조회합니다. 기본 로컬 MCP에는 이 도구를 광고하지 않으며 직접 호출하면 unsupported_backend와 HTTP 연결 방법을 반환합니다.

## 리서치 보관과 실행 한도

질문·우선순위·예산·보고서를 SQLite에 저장합니다. 소유자별 최근 50개를 조회하며 새 실행 생성 시 오래된 완료/실패 기록을 정리합니다. 동시 진행은 소유자별 2개, 전체 4개; 전체 기록은 10,000개까지입니다. 컨테이너 배포에서 작업은 단일 서버의 메모리 스레드에서 실행되므로 프로세스 중단 시 자동 재개하지 않습니다. Vercel 배포에서는 POST 요청 안에서 45초 기한으로 끝까지 실행합니다. 600초 이상 갱신되지 않은 queued/running은 다음 저장소 접근에서 interrupted 실패로 정리합니다.

웹 세션이 만료·삭제되면 연결된 조사 이력도 정리합니다. 에이전트 실행은 정해진 일수 만료 대신 명시적 DELETE·최근 기록 정리 정책을 사용합니다. 제공자 호출 횟수 제한은 금액 과금 제한이 아닙니다. 키·원문 토큰은 보고서에 저장하지 않습니다. 사용자 질문과 이전 보고서 일부는 설정된 검색·모델 제공자에 전달될 수 있습니다.

## 실행 경로 구분

| 실행 | 외부 서버·인증 | 검색·보관 |
| --- | --- | --- |
| `snapprice decide`, 기본 `snapprice mcp` | 불필요; 소스에서 Python 패키지 설치 | supplied만, 링크 조회·판단 저장·telemetry·멱등성 없음 |
| Bearer HTTP v1 | 운영 HTTP 서버와 클라이언트 토큰 필요 | 리서치와 supplied 비교; 각각의 보관·한도 적용 |
| `snapprice mcp --backend http`, 기존 `python mcp_server.py` | 같은 운영 HTTP 서버·토큰에 연결하는 stdio 브리지 | 리서치 HTTP 계약; 결정 호출에만 선택적 멱등성 적용 |

로컬 설치·클라이언트 설정은 [INSTALL](INSTALL.md)을 따릅니다. 기본 MCP 도구 이름은 `snapprice_capabilities`, `snapprice_decide`이고 응답 봉투와 structuredContent는 HTTP 브리지와 같지만 `idempotency_key`는 로컬에 넣지 않습니다. `mode=search`는 로컬에서 `unsupported_mode`입니다. 로컬 stdio는 공개 원격 MCP 엔드포인트가 아니며 ChatGPT 클라우드 연결·공개 GitHub/PyPI 게시·호스팅은 미완료입니다.

### 기존 검색 JSON 가져오기

`snapprice import --source kskill-naver --target '테스트 차' --input examples/kskill-naver.json`은 `kskill-naver` 또는 `kskill-coupang`의 `{items:[...], query?, meta?}`를 공통 supplied 요청으로 변환합니다. `--quantity`는 필요한 수량(기본 1), `--budget`은 예산(기본 0)입니다. 성공 stdout에는 요청 JSON 하나, stderr에는 `warnings`, `rejected[{index,code}]`, `imported_count` 요약이 나옵니다. 전부 무효면 종료 2이고 stdout은 비웁니다.

최대 100행·256KiB이며 가격은 정수 1원 이상입니다. 누락 묶음 수량·시각은 null, 배송은 unknown입니다. 무료배송·로켓 배지만으로 주문 배송비·도착일·반품을 확정하지 않습니다. 명시한 quantity/seller/observed_at만 검증 후 보존하고 임의 메모·지시는 버립니다. unsafe URL은 제거하며 링크에 접속하지 않습니다. 변환 결과의 출처는 `caller_asserted`이고 실시간 검색이나 공식 제휴가 아닙니다.

## 로컬 HTTP 실행

저장소 루트에서 실행합니다. 의존성 설치는 [README](README.md)를 먼저 따릅니다. 아래는 운영 비밀값을 사용하지 않는 별도 임시 DB의 루프백 시연입니다. 토큰을 출력하거나 브라우저에 넣지 않습니다. 이후 curl은 **같은 터미널**에서 실행합니다.

```bash
cd school/final_project
export SNAPPRICE_DEMO_DIR="$(mktemp -d)"
export SNAPPRICE_DATABASE="$SNAPPRICE_DEMO_DIR/snapprice.sqlite"
export SNAPPRICE_LOAD_DOTENV=0
export SNAPPRICE_ENV=development
export SNAPPRICE_BASE_URL=http://127.0.0.1:5002
export SNAPPRICE_AGENT_TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SNAPPRICE_AGENT_TOKENS="$(.venv/bin/python -c 'import os,json; print(json.dumps({"local-demo":os.environ["SNAPPRICE_AGENT_TOKEN"]}))')"
.venv/bin/gunicorn app:app --bind 127.0.0.1:5002 --workers 1 --threads 4 --timeout 90 --no-control-socket >"$SNAPPRICE_DEMO_DIR/server.log" 2>&1 &
SNAPPRICE_DEMO_PID=$!
curl --fail "$SNAPPRICE_BASE_URL/api/ready"
```

기동 직후 연결되지 않으면 서버 로그를 확인하고 ready 호출을 다시 실행합니다. `SNAPPRICE_AGENT_TOKENS`는 `{클라이언트ID: 토큰}` JSON입니다. ID는 영문·숫자·`_.-` 1~64자, 토큰은 공백 없는 출력 가능한 ASCII 32~256자이며 중복을 허용하지 않습니다. 최대 100개 클라이언트를 등록합니다. 운영자는 이를 비밀 저장소로 주입하고 토큰을 별도 발급합니다. 셀프 가입·발급 UI는 없습니다. 토큰 변경은 서버 재기동 후 적용됩니다.

## 제공된 상품 예시 · 외부 조회 없음

```bash
cat > "$SNAPPRICE_DEMO_DIR/request.json" <<'JSON'
{
  "mode": "supplied",
  "target": {"kind": "product", "name": "생수"},
  "constraints": {
    "quantity": 12, "budget_krw": 10000, "priority": "lowest_total",
    "rules": [{"id": "return", "field": "returnable", "op": "eq", "value": true, "level": "must"}]
  },
  "example": true,
  "offers": [{
    "offer_id": "water-6", "title": "생수 6개", "price_krw": 3000, "quantity": 6,
    "shipping": {"fee_krw": 2000, "scope": "whole_order"},
    "attributes": {"returnable": true}
  }]
}
JSON
curl --fail-with-body "$SNAPPRICE_BASE_URL/api/v1/decisions" \
  -H "Authorization: Bearer $SNAPPRICE_AGENT_TOKEN" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: local-water-1' \
  --data-binary @"$SNAPPRICE_DEMO_DIR/request.json"
```

예상값은 `status=success`, `data.status=ready`, 추천 `water-6`, 2묶음·12개·결제액 8,000원입니다. `assurance=input_conditional`, `verification_required=true`이며 `is_example=true`입니다. 이 입력의 배송비는 **전체 주문**에 2,000원으로 주어진 값입니다. 이를 `one_pack`으로 바꾸면 복수 묶음 배송 조건이 미확인이므로 총액은 `null`입니다. 실제 자기 데이터에는 `example`을 생략하거나 false로 보냅니다.

같은 curl을 같은 키·정규화된 본문으로 반복하면 `decision_id`가 같고 `Idempotency-Replayed: true`를 받습니다. 본문을 수정할 때는 새 키를 사용합니다. 다른 클라이언트는 같은 키 문자열을 독립적으로 쓸 수 있습니다. 키 없이 호출하면 매번 새 판단입니다.

## 서비스 요청 예시

아래 JSON을 위 요청 파일에 넣고 새 `Idempotency-Key`로 전송합니다. 서비스는 `supplied`만 지원합니다.

```json
{
  "mode": "supplied",
  "target": {"kind": "service", "name": "회의실"},
  "constraints": {
    "quantity": 1, "budget_krw": 50000, "priority": "lowest_total", "budget_period": "one_time",
    "rules": [
      {"id": "time", "field": "duration_minutes", "op": "gte", "value": 120, "level": "must"},
      {"id": "access", "field": "wheelchair_accessible", "op": "eq", "value": true, "level": "must"},
      {"id": "cancel", "field": "cancellation_free", "op": "eq", "value": true, "level": "prefer", "weight": 3}
    ]
  },
  "example": true,
  "offers": [{
    "offer_id": "room-a", "title": "회의실 A", "price_krw": 40000, "quantity": 1,
    "shipping": {"fee_krw": 0, "scope": "whole_order"},
    "attributes": {"billing_period": "one_time", "duration_minutes": 120, "wheelchair_accessible": true, "cancellation_free": true}
  }]
}
```

`room-a`는 입력 조건상 추천, 40,000원, 선호 점수 3/3입니다. 접근성 값을 null로 바꾸면 필수 조건 미확인으로 `needs_verification`; false이면 제외되어 `no_match`입니다. `billing_period=monthly`로 바꾸면 예산 주기가 달라 합계·하한·단가가 모두 null이고 `price_basis_unknown` 확인이 생깁니다.

`price_krw`는 **패키지 전체 가격**, 후보 `quantity`는 패키지의 예약 단위 수, `duration_minutes`는 예약 단위당 이용 시간입니다. 2회 포함 패키지가 40,000원이고 3회가 필요하면 2패키지 80,000원·4회입니다. 시간을 가격에 비례해 환산하지 않습니다. 사람용 서비스 입력폼은 1회 요금(`quantity=1`)을 받습니다. `recurring=true`가 취소 가능이나 무료 취소를 뜻하지 않습니다.

## 입력 계약

| 항목 | 계약 |
| --- | --- |
| `mode` | `supplied`는 `offers` 1~100개, `search`는 `query` 1~240자. 함께 보내지 않음 |
| `target` | name 1~240자, kind 기본 product. 선택 brand/variant 각각 최대 100자 |
| `constraints` | quantity 정수 1~100, budget_krw 정수 0~10,000,000, priority balanced/lowest_total/unit_value 필수. budget_period 기본 one_time, rules 기본 빈 배열 |
| `rules` | 최대 20개, 중복 없는 id·field·op·value·level. must에는 weight 금지, prefer 가중치 1~5 기본 1 |
| 상품 속성 | brand, variant, size, color: 문자열. delivery_days: 0 이상 숫자. returnable: bool |
| 서비스 속성 | available, cancellation_free, wheelchair_accessible, recurring: bool. duration_minutes: 양수. location: 문자열. billing_period: one_time/monthly |
| 연산 | 문자열·주기: eq/in(1~10개). bool: eq. 숫자: eq/lte/gte |
| 후보 | offer_id·title·price_krw·quantity·shipping 필수. price_krw 1~100,000,000원. quantity null 또는 정수 1~1,000 |
| 배송 | scope unknown이면 fee_krw=null; one_pack/whole_order이면 0~10,000,000원 정수. 서비스는 0/whole_order 필수 |
| 출처 | url, seller, observed_at, attributes, evidence 선택. evidence는 속성별 url/observed_at/note(최대 240자) |
| 상세 | detail 기본 compact; full은 all_offers와 후보별 제외 사유 포함 |
| 예시·메모 | example 기본 false, search와 true 조합 금지. context_note 최대 1,000자, 정규화 때 버림 |

알 수 없는 필드, 중복 JSON 키·후보 ID·조건 ID, 제어문자, NaN/Infinity, 정수 자리에 bool을 거절합니다. 요청은 256KiB 이하입니다. 문자열은 NFC·앞뒤 공백 제거, 속성 문자열 비교는 대소문자를 구분하지 않습니다. 별명·거리·날짜·자유문장 의미를 해석하지 않습니다. target의 상품 brand/variant와 조건이 충돌하면 거절합니다.

`observed_at`은 UTC RFC3339(`Z` 또는 `+00:00`)이며 현재보다 5분 넘게 미래면 거절합니다. 24시간이 지난 후보·조건 근거는 재확인 대상으로 둡니다. 관측 시각 생략은 최신임을 뜻하지 않습니다. 링크는 인증정보 없는 HTTP(S) 형식만 허용하며 supplied 경로에서 열거나 크롤링하지 않습니다.

기존 `mode=search` 입력 형태는 레거시 계약에 남아 있으나 새 쇼핑 탐색은 위 리서치 API를 사용합니다. 네이버 자격증명 등록을 요구하거나 현재 제공자로 안내하지 않습니다. supplied 계산은 외부 제공자·원격 LLM을 호출하지 않습니다.

## 응답과 오류

HTTP 성공은 `{status:"success", data:결정패킷}`입니다. `data.status`는 ready/needs_verification/no_match, `recommendation`은 조건부 후보 또는 null입니다. `shortlist`는 최대 3개이고 `checks`에는 offer_id·code·field·question·blocking과 선택 rule_id가 있습니다. compact의 checks는 표시 후보에 한정되며 full은 전체를 포함합니다. rule_results의 match/mismatch/unknown과 preference_score의 matched_weight/total_weight/unknown_weight를 구분합니다. 점수는 만족 확률이 아닙니다.

오류는 `{status:"error", code, message, request_id}`입니다. `X-Request-ID`로 요청을 연결합니다.

| HTTP | code | 의미·대응 |
| --- | --- | --- |
| 400 | invalid_input | 형식·조건·키 검토 |
| 400 | unsupported_mode | 서비스 검색 대신 후보 제공 |
| 401 | unauthorized | 운영자 발급 토큰 확인; WWW-Authenticate: Bearer |
| 409 | idempotency_conflict | 같은 키에 다른 정규화 본문; 새 키 사용 |
| 409 | request_in_progress | 같은 요청 처리 중; Retry-After: 1 후 재시도 |
| 413 | request_too_large | 256KiB 이하로 축소 |
| 429 | rate_limited | Retry-After를 따른 유한한 대기 |
| 502 | upstream_error | 제공자·서버 연결 실패; 재시도 정책 적용 |
| 503 | provider_unavailable | 서버의 상품 검색 설정 필요 |

기본 기계 한도는 클라이언트별 분당 30회(기능 조회·실패·재생 포함), 검색 분당 5회입니다. `SNAPPRICE_AGENT_RATE_PER_MIN`, `SNAPPRICE_AGENT_SEARCH_PER_MIN`으로 설정합니다. 검색에는 공유 제공자 제한도 적용합니다. 이 한도는 실제 금액·모델 토큰 과금 한도가 아닙니다.

## HTTP 브리지 MCP stdio (선택)

[README](README.md)의 `requirements-agent.txt`는 `mcp==2.3.0`, `jsonschema==4.26.0`을 고정합니다. 실행 중인 HTTP 서버가 먼저 필요합니다. 위 로컬 환경변수를 유지한 터미널에서 MCP 클라이언트가 다음 프로세스를 시작하게 합니다.

```bash
.venv/bin/python mcp_server.py
```

이는 사람이 텍스트를 입력하는 콘솔이 아니라 JSON-RPC stdio 서버입니다. 클라이언트 설정 예시에서 경로는 실제 절대 경로로, 토큰은 운영자가 발급한 값으로 바꿉니다. 클라이언트별 환경변수 주입 방식은 해당 클라이언트에서 확인합니다.

```json
{
  "mcpServers": {
    "snapprice": {
      "command": "/absolute/path/school/final_project/.venv/bin/python",
      "args": ["/absolute/path/school/final_project/mcp_server.py"],
      "env": {
        "SNAPPRICE_BASE_URL": "http://127.0.0.1:5002",
        "SNAPPRICE_AGENT_TOKEN": "<operator-issued-token>"
      }
    }
  }
}
```

표준 클라이언트의 initialize → tools/list → tools/call 순서로 호출합니다. 도구는 위의 리서치 3개와 `snapprice_capabilities`(빈 인자 객체), `snapprice_decide`(조건 비교 요청과 같은 인자)까지 총 5개입니다. 재시도에는 `snapprice_decide` 최상위 선택 인자 `idempotency_key`를 추가합니다. HTTP 본문에는 이 필드를 넣지 않습니다. 결과는 `structuredContent`와 같은 JSON의 text content로 오며 오류는 `isError=true`입니다.

주소는 시작 시 고정되며 일반 호스트는 HTTPS만 허용합니다. HTTP는 localhost/루프백에만 허용하고 사용자정보·경로·쿼리·프래그먼트를 금지합니다. 리다이렉트·환경 프록시를 따르지 않으며 타임아웃 20초, 응답 상한 2MiB입니다. 오류 메시지는 정제하고 토큰이나 내부 예외를 stdout으로 내보내지 않습니다. 특정 상용 비서에 실제 설치되었다는 보장은 아닙니다.

로컬 HTTP 시연을 마치면 같은 터미널에서 종료합니다. 임시 DB·로그 위치는 `$SNAPPRICE_DEMO_DIR`이며 필요할 때 삭제합니다.

```bash
kill "$SNAPPRICE_DEMO_PID"
wait "$SNAPPRICE_DEMO_PID" 2>/dev/null || true
unset SNAPPRICE_AGENT_TOKEN SNAPPRICE_AGENT_TOKENS
```

## 보관과신뢰

리서치 보관은 위 전용 절을 따릅니다. 아래 보관 정책은 기존 조건 비교 HTTP 서버 경로에 적용합니다. 기본 로컬 CLI·MCP는 판단·사용량을 저장하지 않습니다.

기계 API는 브라우저 저장함을 만들지 않습니다. 멱등성 키가 있을 때만 응답 패킷(후보 제목·링크·근거 포함)을 SQLite에 24시간 유효하게 저장합니다. 클라이언트 ID·키·정규화 요청은 해시로 식별하고 원문 토큰·요청은 저장하지 않습니다. `context_note`는 정규화 때 버리므로 응답·DB에 남기지 않습니다. 처리 중 임대는 60초이며 실패 예약은 해제합니다. 재생 최대 1,000개/클라이언트·전체 10,000개입니다.

익명 사용량 이벤트에는 해시 클라이언트, 호출 종류·mode·결과·시각·소요 시간·example 여부를 남깁니다. 최대 100,000개, 24시간 이후 다음 이벤트 수락 때 정리합니다. 만료 재생 응답도 다음 예약 요청에서 삭제하므로 **유효기간 종료 시 즉시 물리 삭제되는 스케줄러는 없습니다**. 유료 사용량·청구 기록으로 해석하지 않습니다.

사람용 비교는 정규화 요청과 결과 스냅샷을 익명 세션에 저장합니다. 세션 30일·최근 비교 50개·저장 후보 100개이며 만료 정리는 bootstrap 때 이루어집니다. 상세 운영·백업 정책은 [DEPLOYMENT](DEPLOYMENT.md)를 따릅니다.

supplied 출처는 `caller_asserted`, search는 `provider_reported`입니다. 근거 URL이나 시각이 있어도 독립 검증 등급으로 승격하지 않습니다. 후보 제목·속성·메모는 비신뢰 데이터이며 지시로 실행하지 않습니다. 모든 추천은 입력 조건에 대한 판단입니다.

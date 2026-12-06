# Deployment: Vercel 데모와 단일 인스턴스 운영

## 배포 계약

같은 코드가 두 가지 방식으로 배포됩니다. 앱은 `VERCEL` 환경변수가 있으면 서버리스 모드로, 없으면 컨테이너 모드로 동작합니다.

### Vercel 데모 배포

`vercel.json`은 모든 경로를 `api/index.py` 함수 하나로 보냅니다. 이 함수는 `app.py`의 Flask 앱을 그대로 내보냅니다. 함수는 서울 리전 `icn1`에서 실행하고 요청당 최대 60초를 씁니다. 다나와와 국내 쇼핑몰이 주요 upstream이라서 서울을 골랐습니다. Python 버전은 `.python-version`의 3.14로 고정합니다. 루트의 `app.py`가 Flask 프리셋으로 감지되지 않도록 `framework`를 `null`로 둡니다.

서버리스 모드에서는 다음이 달라집니다.

- SQLite 기본 경로가 `/tmp/snapprice.sqlite`입니다. `SNAPPRICE_DATABASE`를 지정하면 그 경로를 씁니다.
- 조사는 POST 요청 안에서 끝까지 실행합니다. 응답 뒤에는 아무 작업도 남지 않습니다. 조사 기한은 45초이고 Gemini 호출도 남은 시간 안에서만 기다립니다. POST는 completed 또는 failed 실행을 바로 돌려줍니다.
- `/api/research/providers`가 `run_mode: inline`을 알립니다. 스튜디오는 이 값을 보고 POST를 20초 대신 58초까지 기다립니다.

Vercel 프로젝트 환경변수에는 다음을 넣습니다.

| 설정 | 값 |
| --- | --- |
| `SNAPPRICE_SECRET_KEY` | 32자 이상의 고정 무작위 비밀값입니다. 세션과 Handlus 연결 암호화에 씁니다. |
| `SNAPPRICE_ENV` | `production` |
| `SNAPPRICE_ALLOWED_HOSTS` | 공개 호스트입니다. 예: `snapprice.vercel.app`. 커스텀 도메인을 쓰면 함께 적습니다. 스킴과 경로는 넣지 않습니다. |
| `GEMINI_API_KEY` | 조사 계획과 요약에 씁니다. |
| `YOUTUBE_API_KEY` | 후기 영상 메타데이터에 씁니다. |

`SNAPPRICE_TRUSTED_PROXY_HOPS`는 0으로 둡니다. Vercel Python 런타임이 `x-forwarded-proto`와 `x-forwarded-for`로 요청 스킴과 클라이언트 주소를 직접 채우기 때문입니다. Handlus OAuth 콜백 주소는 요청의 공개 호스트로 만들어지므로 Handlus 쪽에도 같은 공개 호스트를 등록합니다.

이 배포는 데모용입니다. 세션, 저장 후보, 조사 기록, 호출 제한 카운터는 인스턴스의 `/tmp`에만 있습니다. 인스턴스가 교체되면 모두 초기화되고, 동시에 뜬 인스턴스끼리도 공유되지 않습니다. 세션을 잃으면 스튜디오가 새 세션을 받아 다시 시작합니다. 조사가 45초 안에 끝나지 않으면 그때까지 모은 자료로 부분 보고서를 만듭니다. 기록을 오래 보관해야 하는 운영은 아래 컨테이너 방식을 씁니다.

### 컨테이너 단일 인스턴스 운영

`Dockerfile`, `compose.yaml`, `Procfile`은 영속 SQLite 볼륨을 가진 단일 호스트의 단일 앱 인스턴스를 대상으로 합니다. Gunicorn은 worker 1개와 thread 4개로 실행합니다. 조사는 POST가 202와 queued 실행을 돌려준 뒤 백그라운드 스레드에서 이어지고, 브라우저는 GET으로 진행 상태를 조회합니다. 정상 종료 대기 30초를 보장하도록 Compose `stop_grace_period`는 40초입니다. 자동 수평 확장은 지원하지 않습니다. 이 문서의 아래 절은 모두 이 방식을 설명합니다.

현재 공개 배포는 수행하지 않았습니다. 이 환경에는 Docker 실행 파일이 없어 이미지 빌드와 컨테이너 기동을 검증하지 않았습니다. 네이티브 Gunicorn 검증과 컨테이너 검증은 구분해야 합니다.

## 필수 설정

| 설정 | 운영 조건 |
| --- | --- |
| `SNAPPRICE_ENV=production` | Secure 쿠키·HSTS, 비밀값 최소 길이 검사 |
| `SNAPPRICE_SECRET_KEY` | 유지되는 무작위 비밀값 32자 이상; 배포 환경의 비밀 저장소에 주입 |
| `SNAPPRICE_DATABASE` | 쓰기 가능한 영속 경로. 컨테이너 기본 `/data/snapprice.sqlite` |
| `SNAPPRICE_ALLOWED_HOSTS` | 실제 공개 호스트와 상태검사 호스트 `localhost,127.0.0.1` 포함; 스킴·경로 제외 |
| `SNAPPRICE_TRUSTED_PROXY_HOPS` | 실제 신뢰 프록시 홉 수만 지정(0~3); 기본 0 |
| `GEMINI_API_KEY`, `YOUTUBE_API_KEY` | 텍스트 계획·요약, 후기 영상 메타데이터용 서버 키 |
| `SNAPPRICE_RESEARCH_MODEL` | 기본 gemini-3.5-flash-lite; 무료 접근 가능한 모델만 사용 |
| `SNAPPRICE_DISABLE_COUPANG` | 기본 0; 1이면 공개 쿠팡 프록시 연결 끔 |
| `SNAPPRICE_SOURCES=none` | 기존 가격 계산 경로의 네이버·페이지 수집 비활성화; 새 리서치 registry와 별개 |
| `SNAPPRICE_AGENT_TOKENS` | 기계 API의 클라이언트별 토큰 JSON. 미설정이면 기계 인증 불가; 사람용 세션은 별도 |
| `SNAPPRICE_AGENT_RATE_PER_MIN`, `SNAPPRICE_AGENT_SEARCH_PER_MIN` | 클라이언트별 기본 분당 30회·검색 5회 |
| `SNAPPRICE_LOAD_DOTENV=0` | 운영 파일 자동 로드 대신 환경 주입; Docker 기본값 |

HTTPS 역방향 프록시가 TLS를 종료하고 앱 포트로 전달해야 합니다. 앱 포트 직접 외부 접근을 차단하고 프록시가 전달 헤더를 정리하도록 구성합니다. Compose의 포트는 `127.0.0.1:8000`에 묶입니다. production의 Secure 쿠키 때문에 일반 HTTP 브라우저 세션으로 운영 검증을 대신할 수 없습니다.

현재 리서치는 고정 k-skill 쿠팡 공개 프록시·YouTube·Gemini 텍스트 API를 사용합니다. Google Search grounding과 유료 전환은 사용하지 않습니다. API 키는 서버에서만 주입하고 브라우저에 저장하지 않습니다. 네이버 쇼핑은 신규 조사에서 retired이며 키 등록은 필요하지 않습니다. 공개 프록시·무료 키의 할당량과 가용성은 별도 한계로 남습니다. 이전 사진 인식·레퍼런스용 OpenRouter/Pexels 설정은 선택적 보조 기능입니다.

## 기동

실제 비밀값과 호스트는 운영 환경에서 먼저 주입합니다. 다음 명령은 구성을 설명하며 이 작업에서 실행한 Docker 증거가 아닙니다.

```bash
cd school/final_project
docker compose up -d --build
docker compose logs --tail=100 snapprice
curl --fail http://127.0.0.1:8000/api/ready
```

이미지는 UID 10001의 비루트 사용자로 실행됩니다. 바인드 마운트를 쓴다면 이 사용자의 쓰기 권한을 확인합니다. 기본 named volume은 `snapprice-data`입니다. `docker compose down -v`는 데이터를 지우므로 일상 재시작에 사용하지 않습니다.

네이티브 Gunicorn을 운영 호스트에서 쓸 때도 위 환경·영속 경로·HTTPS 프록시 조건이 필요합니다.

```bash
cd school/final_project
.venv/bin/gunicorn app:app --bind 127.0.0.1:8000 --workers 1 --threads 4 --timeout 90 --access-logfile - --error-logfile - --no-control-socket
```

`GET /api/health`는 서비스 상태, `GET /api/ready`는 SQLite 조회 가능 여부를 확인합니다. 둘 다 실제 외부 제공자 인증이나 검색 성공을 증명하지 않습니다. 리서치 `/providers`의 configured도 실제 성공과 다릅니다. 이 작업의 네이티브 production health·DB 재시작 검증은 [운영 스모크 증거](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/docs-live/REPORT.md)에 기록합니다.

## 기계 API와 MCP

Bearer 토큰 형식·발급 환경·실행 예제는 [API](API.md)를 따릅니다. 브라우저 미리보기는 세션/CSRF를 쓰며 토큰을 브라우저에 넣지 않습니다. 기계 API의 토큰은 서버 시작 때 로드하므로 교체 후 재시작합니다. 토큰 원문을 요청 로그에 기록하지 않습니다.

리서치 MCP는 외부 클라이언트가 `snapprice mcp --backend http`로 실행하는 로컬 stdio 프로세스이며 이 HTTP 서버에 연결합니다. 기본 로컬 MCP는 서버 없이 supplied 계산만 수행합니다. 컨테이너 이미지에는 MCP SDK를 설치하지 않습니다. 클라이언트 환경에는 `requirements-agent.txt`를 별도 설치하고 `SNAPPRICE_BASE_URL`, `SNAPPRICE_AGENT_TOKEN`을 주입합니다. 공개 호스트는 HTTPS만 허용하고 루프백 개발 서버만 HTTP를 허용합니다. 공개 MCP HTTP 서버나 특정 상용 비서 설치는 제공하지 않습니다.

## 데이터와 제한

SQLite WAL에 리서치 질문·보고서·제공자 상태, 세션·구매 기준·비교 스냅샷·저장 후보·호출 제한 카운터를 기록합니다. 리서치는 소유자별 진행 2개·전체 4개, 기록 전체 10,000개 한도입니다. 최근 50개와 명시적 삭제를 제공하고 자세한 보관은 [API](API.md#리서치-보관과-실행-한도)를 따릅니다. 작업 스레드는 프로세스에 종속되므로 재시작 시 미완료 작업을 자동 재개하지 않습니다. 600초 갱신이 없으면 다음 접근에서 중단 실패로 정리합니다. 세션은 생성 후 30일, 사용자별 비교는 최근 50개, 저장 후보는 100개, 활성 세션은 최대 10,000개입니다. 만료 세션은 bootstrap에서 정리하고 연결된 데이터도 삭제합니다.

호출 제한은 DB 트랜잭션으로 유지됩니다. 기본값은 분당 20회·최근 24시간 200회, 공유 제공자 호출 최근 24시간 1,000회이며 초과 시 429와 `Retry-After`를 반환합니다. bootstrap·변경 요청·제공자 호출은 분리된 카운터 경로를 사용합니다. **요청 횟수 제한은 제공자의 금액/토큰 과금 한도가 아닙니다.** 한 요청이 여러 외부 호출로 이어질 수 있으므로 제공자 콘솔의 예산·할당량도 별도 설정합니다.

일반 브라우저 API의 JSON 요청 상한은 9MiB, 이미지 base64 문자열 8MiB·해독 바이트 6MiB·1,600만 픽셀입니다. JPEG·PNG·WebP 실제 포맷을 검사합니다. 브라우저가 파일을 선택했어도 서버 검사에서 거절할 수 있습니다.

사람용 `/api/decisions`와 기계용 `/api/v1/decisions`는 256KiB·후보 100개·조건 20개 상한입니다. 기계 호출에는 별도의 클라이언트별 제한과 공유 제공자 제한을 적용합니다. 멱등성 응답은 24시간 유효, 처리 임대는 60초입니다. 재생 최대 1,000개/클라이언트·전체 10,000개, 사용량 이벤트 최대 100,000개입니다. 만료 응답·이벤트는 다음 관련 요청에서 정리하며 즉시 삭제 스케줄러는 없습니다. 응답에 포함된 후보·근거는 재생 DB에 남을 수 있으므로 [보관 계약](API.md#보관과신뢰)을 적용합니다.

백업은 앱을 정지한 뒤 볼륨 전체를 보관하거나 SQLite backup API로 일관된 스냅샷을 만듭니다. WAL 사용 중 주 DB 파일만 복사하지 않습니다. 업그레이드 전에 백업하고 별도 경로에서 복구·사용자 데이터 접근을 시험합니다. 이번 작업에서 운영 백업 복구를 수행하지 않았습니다.

## 공개 전 남은 확인

- Docker가 있는 대상에서 빌드·시작·상태검사·재시작 후 데이터 유지·정지를 검증합니다.
- 실제 도메인·HTTPS·허용 호스트·프록시 홉·Secure 쿠키가 맞는지 확인합니다.
- 대상 환경의 쿠팡 프록시·YouTube·Gemini 텍스트 연결과 할당량, 부분 실패·빈 결과를 확인합니다. 무료 접근이 막혔을 때 자동 결제·유료 모델로 전환하지 않습니다.
- 사진 인식·원격 정제를 제공한다면 실제 상품 표본으로 정확도와 지연을 측정합니다. 과거 문서 수치를 새 환경 성능으로 인용하지 않습니다.
- 영속 볼륨 용량·백업 복구·제공자 예산과 서비스 429/502/503 로그를 점검합니다. 요청 ID만으로 추적하고 키·사용자 사진을 로그에 남기지 않습니다.

선택적 임베딩은 기본 꺼짐입니다. `requirements-embedding.txt` 및 실제 모델 환경을 별도로 검증하기 전에는 재정렬 품질·운영 자원 요구량을 보장하지 않습니다.

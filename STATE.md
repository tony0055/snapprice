# State · SnapPrice

기준일: 2026-10-08. HTTP 앱 `5.0.0`, 보조 판단 계약 `1.0`, 정책 `kr-purchase-1`.

## 현재 구현

루트 화면은 상품 탐색·후기 자료·비교를 실행하는 쇼핑 리서치 스튜디오입니다. 웹과 HTTP MCP가 같은 research service, 소유자별 SQLite 실행 이력과 단계·출처 보고서를 사용합니다. `/compare`와 기본 로컬 CLI/MCP는 기존 supplied 조건 비교를 유지합니다. 제품 범위는 [PRODUCT](PRODUCT.md), 실행은 [README](README.md), 연결과 보관은 [API](API.md)가 정본입니다.

현재 기본 연결은 k-skill 쿠팡 공개 프록시, YouTube 메타데이터 검색, Gemini 3.5 Flash-Lite 텍스트 계획·요약입니다. 3.8 Flash 연결에서는 지연·할당량 문제가 있어 현재 기본을 무료 텍스트 응답이 확인된 3.5 Flash-Lite로 변경했습니다. Google Search grounding은 제외하고 유료 전환·선불 결제를 수행하지 않았습니다. 네이버 쇼핑은 retired 상태이며 신규 키 등록을 요구하지 않습니다. 결정 근거는 [RESEARCH](RESEARCH.md)입니다.

## 확보한 증거

- 현재 세션의 [Gemini 텍스트 200 응답](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/google-free-lite-probe.json), [YouTube 200 메타데이터](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/youtube-live-probe.json), [쿠팡 200·5개 상품](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/coupang-live-probe.json)이 저장되어 있습니다. 공급자별 단일 응답은 전체 스튜디오 완료나 미래 무료 사용 보장이 아닙니다.
- 설치형 agent 작업은 신규 리서치 계약 RED→GREEN, 기존 로컬 기능 회귀, 별도 설치 wheel의 raw MCP 32메시지 initialize/list/start/status/후속 비교를 통과했습니다. 실제 HTTP와 테스트 제공자를 사용했으며 유료 API 검증과 구분합니다. [agent 보고서](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/agent/REPORT.md).
- 후속 실제 MCP 검증은 설치 wheel→별도 Flask 서버의 기본 제공자 registry로 후기 조사 1건을 실행했습니다. 4.56초 내 completed, YouTube 메타데이터 출처 8개와 Gemini 3.5 Flash-Lite 요약을 받았고 실제 제공자 3회 호출이 모두 200입니다. [실제 MCP 요약](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/agent/mcp-live-summary.json)과 [원본 JSON-RPC](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/agent/raw-MCP-live.jsonl)에 기록했습니다. 영상 내용 분석이나 유료 grounding은 수행하지 않았습니다.
- 문서·운영 검증 시점의 루트5+서비스192 검사가 통과했습니다. 이후 공유 작업이 계속되므로 최종 통합 검사 수치는 상위 작업의 최종 증거를 따릅니다.
- 현재 제공자·API·배포 문서를 코드와 대조하고 별도 임시 DB의 native Gunicorn production health/ready 200·Secure 쿠키·HSTS·Host 차단·DB 유지 재시작 확인을 통과했습니다. 실제 판정·원본 응답은 [docs-live 보고서](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/docs-live/REPORT.md)를 따릅니다. Docker 실행·공개 배포로 해석하지 않습니다.

## 최종 확인과 남은 운영 범위

최신 화면은 제품을 고르면 실제 질문으로 이어지는 사진 히어로, 포인터 spring, 첫 진입 스크롤 모션, 움직이는 탭 표시자와 공통 유리/그림자 토큰을 사용합니다. 1500·390·320px, 키보드·다크·동작/투명도 감소·JavaScript 없음, 실제 보고서와 약81px 하단 여백을 확인했습니다. 최신 루트5+서비스195+프런트20 검사가 통과했고 독립 모션 검토는 APPROVE입니다. 새 실제 무료 API 조사7후보·8출처와 서버 reload 이후 동일 기록 복원도 확인했습니다. [인터랙션 검증](MOTION-VERIFICATION.md)과 [현재 OMO 기준](../../.omo/ulw-loop/snapprice-motion-20261008/goals.json)이 최신 근거입니다. 앞선 레이아웃·타이포 검증은 [화면 개선 검증](VISUAL-VERIFICATION.md)에 있습니다.

2026-10-08 최종 확인: Ego Lite 1440/390px에서 실제 헤드폰·키보드 조사, 10만원→5만원 후속 예산 변경, 저장·새로고침·기록 재열기, 키보드·동작 감소 설정을 통과했습니다. 루트 5개+서비스 195개+프런트 11개 검사가 통과했고 디자인 검토 H1/M1/M2는 해결 판정입니다. Gunicorn 확인용 서버에서도 실제 상품 검색과 Gemini 보고서 생성이 완료됐습니다. [실행·검증 결과](LIVE-VERIFICATION.md), [현재 OMO 기준](../../.omo/ulw-loop/snapprice-live-studio-20261008/goals.json)을 참조합니다.

공개 배포, Docker 컨테이너 기동, 실제 TLS·도메인, 운영 백업 복구, 상용 비서의 공식 설치, 주문·결제·유료 사용자 실험은 완료하지 않았습니다. 공급자 전체 시장 범위·후기 신뢰도·추천 정확도 우위도 검증하지 않았습니다. [공개 전 확인](DEPLOYMENT.md#공개-전-남은-확인)을 따릅니다.

## 2026-11-08 디자인·UX 완성 작업

세 화면(`/`, `/compare`, `/agents`)을 AI-native Director System 문서 프리셋 기준의 공통 틀(`templates/base.html`, `static/css/preset.css`·`app.css`, `static/js/theme.js`)로 통일했습니다. 밝게/어둡게 전환은 세 화면에서 같은 값으로 유지됩니다. 기준과 파일 역할은 [DESIGN](DESIGN.md)에 있습니다.

조사 화면은 첫 화면에서 바로 질문을 쓰도록 바꿨습니다. 함께 고친 것:
- 조사 방식 선택 중복을 하나로 합쳤습니다.
- 연결 상태 문구가 서버가 확인한 사실만 표시합니다.
- 진행 확인에 3분 상한을 두고, 탭이 숨겨지면 확인을 멈춥니다.
- 브라우저 뒤로가기·앞으로가기를 지원합니다.
- 기록 삭제를 6초 동안 되돌릴 수 있습니다.
- 없는 조사, 후보 0개, 실패 후 다시 시도할 방법을 화면에 보여 줍니다.
- 후보 비교 조사에 비교표를 붙였습니다.

`/agents`의 옛 경로를 고치고, 닫힌 영역 안에 숨어 있던 복사 버튼 피드백을 버튼과 전역 알림으로 옮겼습니다. `/compare`의 "실시간 검색 미연결" 문구는 이 화면이 하는 일을 설명하도록 바꿨습니다.

확인한 결과:
- 서비스 206개, 프런트 20개 검사가 통과했습니다.
- Ego 브라우저로 3화면 × 1440/390px × 밝게/어둡게 12가지 조합 모두 가로 넘침이 없었습니다.
- 실제 리뷰 조사는 후보 5개·출처 8개로 끝까지 완료됐습니다.
- 뒤로가기, 없는 조사, 삭제 되돌리기, 테마 유지, 키보드 초점, 동작 줄이기를 확인했습니다.
- 명암비는 두 테마 모두 4.5:1 이상입니다.
- 증거는 [snapprice-final-ux-20261108](../../.omo/evidence/ulw/snapprice-final-ux-20261108/)에 있습니다.

같은 날 k-skill 쿠팡 공개 프록시가 쿠팡 측 403(과도한 호출로 이용 제한)을 받아 502를 반환했습니다. 그래서 제품 탐색·후보 비교 조사는 실패하며, 화면은 이를 "최근 실패"와 재시도·리뷰 조사 전환 버튼으로 보여 줍니다. 공급자 복구 전까지 제품 탐색의 실제 성공은 확인하지 못했습니다. 프로젝트 `.venv`는 삭제된 anaconda Python을 가리켜 실행되지 않으므로 다시 만들어야 합니다.

## 2026-11-08 조사 실패 수정과 사용성 점검

제품 탐색이 실패하던 원인은 두 가지였습니다. 첫째, 유일한 상품 제공자인 k-skill 쿠팡 공개 프록시가 쿠팡 측 403(과도한 호출로 이용 제한)을 받아 502를 반환했습니다. 둘째, Gemini 무료 할당량이 차면 대화형 질문이 그대로 검색어가 되어 관련 없는 상품만 돌아왔습니다.

조치:
- 다나와 가격비교 제공자(`providers/danawa.py`)를 추가했습니다. 키가 필요 없고, 판매처 수·최저가·평점·주요 사양을 함께 받습니다. 결과가 없으면 예시로 바꾸지 않고 오류로 끝냅니다.
- 같은 단계를 맡을 다른 도구가 있으면, 최근 15분 안에 실패한 도구는 건너뜁니다.
- AI가 검색어를 정리하지 못하면 규칙으로 질문에서 검색어를 뽑습니다(`keyword_query`).
- 비교 질문은 제품별로 나눠 각각 검색합니다(`compared_items`).
- 다나와 분류가 주변용품·액세서리인 상품은 본체 후보에서 제외합니다.
- 조사 화면은 첫 화면에 히어로와 질문 칸만 두고, 결과·기록·연결 상태를 별도 구간으로 나눴습니다.

[scripts/usability_check.py](scripts/usability_check.py)는 실제 서버에 대해 5가지 사용자 과제를 두 입력 방식(문장형 A, 키워드+예산 B)으로 실행하고, 브라우저로 화면 기준을 잽니다. 첫 실행에서 찾은 문제를 고친 뒤, 마지막 실행에서는 10건 모두 성공했고(응답 중간값 4.5초) 화면 문제도 없었습니다. 서비스 검사는 211개가 통과합니다. 증거는 [snapprice-research-fix-20261108](../../.omo/evidence/ulw/snapprice-research-fix-20261108/)에 있습니다. 실행 예: `python scripts/usability_check.py --base-url http://127.0.0.1:5099 --ui`. 연속 실행은 기본 분당 호출 한도에 걸리므로 점검용 서버는 `SNAPPRICE_RATE_PER_MIN=120`으로 띄웠습니다.

## 이전 작업

이전 구매 계산·로컬 툴킷 검증은 [VERIFICATION](VERIFICATION.md), [보관 문서](../../docs/archive/snapprice-pre-g001-2026-10-08.md), [이전 툴킷 증거](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/)에 있습니다. 이전 성공은 기존 기능의 근거이며 새 리서치 제공자·화면의 증거가 아닙니다.

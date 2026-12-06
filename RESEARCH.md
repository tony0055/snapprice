# 현재 제공자와 제품 방향

확인일: 2026-10-08. SnapPrice의 중심은 실제 상품 탐색·후기 자료·후속 비교입니다. 기존의 “검색 이후 계산만 수행” 방향을 바꾸고, supplied 계산 도구는 보조 경로로 유지합니다. 예전 경쟁 조사 자료는 [출처 대장](research/source-ledger.json)에 보존합니다.

## 현재 선택

| 연결 | 확인한 인터페이스와 자료 | 제품의 사용 범위 |
| --- | --- | --- |
| k-skill 쿠팡 검색 | 공개 프록시의 `GET /v1/coupang/products/search`, keyword와 limit. [제작자 문서](https://github.com/NomaDamas/k-skill/blob/main/docs/features/coupang-product-search.md) | 고정 호스트에서 상품명·가격·사진·제휴 링크를 받음. 호출자 쿠팡 키 불필요. 일부 상품 목록이며 전체 시장 검색·SLA 보장 아님 |
| YouTube Data API | search 응답의 영상 제목·설명·채널·게시일. [공식 search 문서](https://developers.google.com/youtube/v3/docs/search/list) | 후기 영상 후보 탐색. 영상·자막을 시청하거나 분석하지 않음 |
| Gemini 텍스트 | `generateContent`로 검색 계획과 확보 자료 요약. [공식 API 문서](https://ai.google.dev/api/generate-content) | 현재 기본 gemini-3.5-flash-lite, 별도 thinking 설정 없음. 요청에 Google Search grounding tools를 넣지 않음 |

이번 세션의 [텍스트 생성 응답](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/google-free-lite-probe.json), [YouTube 응답](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/youtube-live-probe.json), [쿠팡 5개 상품 응답](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/coupang-live-probe.json)은 HTTP 200을 기록합니다. 이는 해당 시점의 응답 관측이며 무제한 무료·미래 가용성·결제액 검증을 뜻하지 않습니다. 새 통합 실행과 화면의 검증 상태는 [STATE](STATE.md)를 따릅니다. 요금 결제·유료 전환·신규 가입은 수행하지 않았습니다.

Google grounding은 이 키의 무료 경로에서 이용할 수 없었고 선불/할당량 오류가 관측되어 현재 구현에서 제외했습니다. 텍스트 생성의 성공을 grounding 성공으로 바꾸어 설명하지 않습니다. 제공자별 한도와 [공식 가격 안내](https://ai.google.dev/gemini-api/docs/pricing)는 운영 시점에 다시 확인합니다.

## 네이버에 대한 정정

앞선 문서의 “종료 여부 미확인”과 “네이버 키 필요” 설명을 정정합니다. [현재 네이버 API 이용약관](https://developers.naver.com/products/terms)의 2026-07-31 시행 부칙은 개발자센터 Search API 중 쇼핑·책·학술정보 제공이 2026-07-31 24:00에 종료된다고 명시합니다. 같은 문서의 검색 API 정책 2.3은 데이터를 AI에 입력하거나 학습·개선·평가·노출에 활용하는 행위를 금지 대상으로 적습니다. 2026-10-08에 원문을 다시 가져와 [관측본](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/docs-live/naver-terms-live.html)을 저장했습니다.

따라서 네이버 키 등록을 요구하거나 네이버 데이터를 새 AI 조사 입력으로 사용하지 않습니다. 코드에 남은 이전 어댑터는 신규 조사에서 retired 상태입니다. 이미 확보한 JSON의 로컬 형식 변환 기능을 네이버의 현재 API 가용성·사용 허가로 해석하지 않습니다.

## 출처와 한계

쿠팡 응답은 제휴 링크와 제공자의 배송 표시를 포함합니다. 링크 제공자가 구매 수수료를 받을 수 있음을 밝혀야 하며 무료배송 배지만으로 실제 주문 배송비를 확정하지 않습니다. YouTube 제목·설명은 실제 영상의 주장 검증이 아닙니다. 모델이 관련 후보를 잘못 묶거나 질문에서 예산을 잘못 추출할 수 있어 보고서의 검색어·출처·불확실성을 검토할 수 있게 합니다.

키·모델 접근성·공개 프록시·정책은 변할 수 있습니다. 이 문서는 현재 결정의 근거이며 외부 제공자를 대체하는 보증이나 전체 경쟁 시장 조사 완료 선언이 아닙니다.

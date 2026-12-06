# 화면 개선 검증 · 2026-10-08

확인 주소: http://127.0.0.1:5178/ . 로컬 Gunicorn 서비스입니다. 공개 배포는 이번 작업에 포함하지 않았습니다.

- Taste Skill의 실제 화면을 Ego로 확인한 뒤 사진·큰 제목·중성색·여백을 SnapPrice에 적용했습니다. 반투명 종이 중첩은 제거하고, 실제 DOM 탭과 독립 설명 패널로 교체했습니다.
- 내장 imagegen으로 히어로 정물을 생성했습니다. 원본 PNG를 보존하고 같은 구도의 298KB JPG를 전달합니다. [이미지·프롬프트](static/img/studio/PROVENANCE.md)는 상품 검색 결과와 구분합니다.
- 1440·768·390·320px에서 가로 넘침이 없고, 세 탭/양식 작업 선택 및 방향키·Home/End 동기화를 확인했습니다. 포인터 전환은 실제 실행 중인240ms WAAPI를 관측했고 reduced-motion과 키보드 전환은 애니메이션0개였습니다.
- 빈 화면과 실제 저장 보고서(상품6개·출처7개)를 끝까지 스크롤했습니다. 출처를 펼친 상태에서 마지막 푸터 콘텐츠 아래 약81px가 남았습니다. 상품 사진6개가 로드됐습니다. 저장 기록 버튼 재열기와 예시 질문 입력도 확인했습니다. 새 유료 API 호출이나 주문은 수행하지 않았습니다.
- 실제 페이지와 [디자인 표준 화면](static/design-standard.html)의 다섯 글자 역할은 네 폭에서 크기·행간·굵기가 모두 일치합니다. 다크 모드의 선택 텍스트와 skip link도 각각 어두운 글자/밝은 바탕으로 확인했습니다. 의미색 대비13쌍은4.5:1 이상입니다.
- 프로젝트 가상환경으로 루트5+서비스195, 프런트12 검사 및 JS 구문 검사가 통과했습니다. 시스템 Python의 의존성 누락 실패는 기록에 남기고 가상환경 결과와 구분했습니다. Lighthouse CLI는 설치되어 있지 않아 Lighthouse 점수는 주장하지 않습니다.

기준: [디자인 표준](design-standard/README.md), 실제 `static/css/studio.css`, 이에 동기화한 `.impeccable/design.json`. 발표용 고정 캔버스가 아닌 반응형 웹으로 적용했습니다.

증거: [현재 실행 디렉터리](../../.omo/evidence/ulw/snapprice-visual-refinement-20261008/G001-snapprice-studio-presents-a-polished/a1/). `browser-checks.json`, `desktop.png`, `mobile.png`, `tablet.png`, `dark-access.png`, `report-bottom.png`, `standard-mobile.png`, `regression.txt`, `final-frontend-tests.txt`, `review.md`, `review-delta.md`, `source-manifest.json`을 참조합니다. 브라우저가 유지하던 이전 CSS는 명시적 reload로 갱신했고 최종 검증은 현재 규칙을 읽었습니다. Git 저장소가 아니므로 파일 SHA-256 명세를 사용합니다.

서비스 제공자·MCP·운영 검증의 이전 증거는 [LIVE-VERIFICATION](LIVE-VERIFICATION.md)에 있습니다. 이번 화면 검증을 추천 정확도·후기 내용 분석·공개 운영 검증으로 확대하지 않습니다.

# 검증 결과 · Toolkit 1.0 · 2026-10-08

설치형 도구와 웹 개편의 로컬 통합 검증을 완료했습니다. 공개 배포·상용 비서 연결 완료를 뜻하지 않습니다.

| 검증 | 실제 관측 |
|---|---|
|최종 루트 검사|루트5 + 서비스176 테스트 통과|
|판단 회귀|독립48사례 기대값 일치, 필요한 확인22/22. 합성 사례이며 시장 정확도가 아님|
|격리 설치|소스 설치 및 체크아웃 밖 wheel 설치 후 상품/서비스 CLI, 잘못된/과대 입력, 두 후보 어댑터 통과|
|로컬 MCP|실제 initialize/list/call 정상·오류 응답; 서버·토큰 없이 supplied 비교|
|화면|1440px/390px 첫 입력1개, 조건 펼침, 예시·직접 서비스 후보, 배송비 보완, 저장·재로드·삭제, 키보드와 가로 넘침 확인|
|배포 스킬|브라우저에서 받은 ZIP이 원본과 SHA256 일치. 지침·예시3파일, 엔진은 별도설치|
|디자인|Taste/Impeccable/design-review 프로젝트 로컬 설치. 독립 화면·소스 리뷰 승인, 실제 토큰270참조 추가|
|연구|33개 출처 캡처를 1차 출처·탐색목록·실패페이지·단일요청 관찰로 분류. 경쟁 제품 실행/유료수요 실험은 하지 않음|

근거: [실제 브라우저](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/browser-qa.md), [최종 검사](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/root-verification-final.log), [격리 설치·MCP](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/toolkit/REPORT.md), [48사례](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/benchmark.json), [독립 디자인 리뷰](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/design-review-independent.md), [최종 소스 매니페스트](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/source-manifest.json), [정리 기록](../../.omo/evidence/ulw/snapprice-toolkit-20261008/G001-snapprice-in-school-final-project-be/a1/cleanup.json).

첫 화면 편집 컨트롤은6개에서1개로 줄었습니다. 이는 입력 복잡도 관측이며 전환율·토큰 비용 절감 측정이 아닙니다. 배송비0/주문전체 보완 후 예시 후보가3600원으로 재계산되고 예시 표시는 유지됐습니다. 기존 HTTP 인증·멱등성·세션 격리는 최종 회귀에 포함됩니다.

조사 결론과 경쟁 비교는 [RESEARCH](RESEARCH.md), 설치 방법은 [INSTALL](INSTALL.md), 운영 조건은 [DEPLOYMENT](DEPLOYMENT.md)에 있습니다. 이전 v5의 상세 검증은 [보관 기록](../../docs/archive/snapprice-v5-verification-2026-10-08.md)에 보존했습니다.

QA용5179 서버와 임시 DB는 정리하고 사용자가 확인할5178 미리보기만 유지합니다. 이 폴더는 Git 저장소가 없어 커밋 대신 소스 해시를 기록했습니다.

미검증: 공개 GitHub/PyPI 게시, Docker 기동, 실시간 네이버 운영 키, 공개 HTTPS·백업복구, 상용 비서 설치, 고객수요·매출, 실제 토큰비용. 서비스 실시간 검색·자동 구매·결제는 제공하지 않습니다.

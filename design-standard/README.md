> 대체됨(2026-11-08): 현재 디자인 기준은 [DESIGN.md](../DESIGN.md) 와 `static/css/preset.css`입니다. 이 문서는 이전 시트러스·SUIT 디자인의 기록입니다.

# SnapPrice 디자인 표준

1. 방향: 제품 사진과 큰 한국어 제목이 이끄는 소비자 쇼핑 리서치 스튜디오.
2. 청중과 목적: 구매 전 탐색·리뷰 수집·후보 비교를 한 문장에서 시작하려는 사용자.
3. 구성: 왼쪽 설명·오른쪽 정물 사진, 아래 독립된 도구 탭과 실제 조사 공간.
4. 표현: 차가운 중성색, 시트러스 강조 하나, 자체 호스팅 SUIT. 다이얼 7 / 6 / 3.
5. 검증: 1440·390·320px, 200% 상당 폭, 다크·reduced-motion, 탭·보고서·푸터를 실제 브라우저에서 확인.

사용자 참고 이미지의 큰 타이포·실물감·여백을 구조적 기준으로 삼았습니다. 특정 라이브러리나 공식 디자인 시스템의 복제품이 아닌 기존 Flask + native CSS 구현입니다. 공유 designing-decks-and-motion의 역할 토큰·간격·근거 구분 원칙을 반응형 웹에 매핑하며 고정 1920×1080 캔버스나 발표용 글자 크기는 적용하지 않습니다.

값의 정본은 `../static/css/studio.css`입니다. [확인 화면](../static/design-standard.html)은 그 CSS를 직접 불러옵니다. 실제 화면 검증은 현재 OMO attempt의 root QA 증거를 참조하며 이 문서 자체는 통과 증거가 아닙니다.

[모션·재질 계약](motion-material.md): 사진의 실제 질문 프리셋, spring pointer, one-shot scroll reveal, 탭 표시자, glass/elevation 및 접근성 fallback. 표준 화면에서 실제 선택·진입 버튼을 조작할 수 있습니다.

# 인터랙션 근거 · 2026-10-08

Ego Lite에서 실제 페이지와 공식 문서를 확인했습니다.

- [Emil Kowalski · Animations on the Web](https://animations.dev/): 설명을 읽기 전에 움직임으로 성격을 보여주는 히어로를 관찰했습니다. SnapPrice에는 움직임의 목적을 제품 선택과 질문 작성으로 연결하고, 읽는 결과에는 반복 장식을 두지 않는 방향을 적용합니다. 유료 강의 내용에 접근한 것은 아닙니다.
- [MDN · animation-timeline](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/animation-timeline): 스크롤·요소 노출을 진행률로 사용할 수 있지만 일부 주요 브라우저에 지원 차이가 있습니다. 스크롤 효과는 기능 감지로 추가하고, 기본 콘텐츠는 항상 읽을 수 있어야 합니다. animation shorthand 뒤에 timeline 선언을 둡니다.
- [MDN · backdrop-filter](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/backdrop-filter): 반투명 배경을 통해 뒤의 실제 콘텐츠를 처리합니다. 조상에 opacity 또는 filter 등이 있으면 backdrop root 경계가 달라집니다. 유리 패널의 상시 부모 투명도를 낮추지 않고, 지원하지 않는 환경에는 불투명 표면을 제공합니다.

설계 기준은 설치된 animate·emil-design-eng·apple-design입니다. 기존 색·타입·간격에 모션과 재질 역할을 더합니다. 미세한 포인터 기울기는 마케팅 사진에 한정하고, 키보드·동작 감소·투명도 감소 환경에는 즉시 반응하는 대안을 제공합니다. 상단 탐색·사진 컨트롤에 유리를 사용하며 보고서 본문에는 안정적인 읽기 표면을 유지합니다.

구현과 실제 검증은 `design-standard/` 및 현재 motion OMO 증거를 따릅니다. 이 조사는 구현 성공이나 모든 브라우저 호환을 증명하지 않습니다.

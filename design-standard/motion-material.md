> 대체됨(2026-11-08): 현재 디자인 기준은 [DESIGN.md](../DESIGN.md) 와 `static/css/preset.css`입니다. 이 문서는 이전 시트러스·SUIT 디자인의 기록입니다.

# 모션과 재질

값의 정본은 `../static/css/studio.css`, 동작은 `../static/js/studio-motion.js`입니다. 확인 화면은 두 파일을 직접 공유합니다. 기존 SUIT 글자 역할과 마지막 콘텐츠 아래80px는 유지합니다.

## 목적과 경계

- 제품 사진 진입은 컨트롤러 초기화 시 한 번만 실행합니다. 키보드/포인터·동작 감소 설정 전환으로 다시 시작하지 않으며 No-JS 기본은 보이는 상태입니다. 첫 방문의 제품 사진은 설명과 발견을 돕습니다. 헤드폰·카메라·스피커의44px 실제 버튼을 누르면 질문 예시와 예산을 확인합니다. 별도 시작 버튼만 composer에 질문·예산·discover를 입력하고 포커스합니다. 사진 선택·hover는 API를 호출하거나 조사를 제출하지 않습니다.
- 정물 사진은 fine pointer에서만 spring(mass1 / stiffness100 / damping10)으로 기울어집니다. 위치 입력은 x/y±2.5°, 실제 spring 출력은 x/y±3° 이내입니다. 반전은 속도를 이어받고, leave 뒤 중립으로 정착한 다음 RAF를 종료합니다. 동작 감소·coarse pointer·페이지 숨김·focus 시 즉시 정리합니다.
- 설명·도구 소개·조사 제목은 IntersectionObserver로 한 번만 진입합니다. transform/opacity300ms, 동일 관찰 묶음은50ms 간격입니다. 초기 CSS는 숨기지 않아 JavaScript 실패에도 읽힙니다. 사진 scroll depth는 `@supports(animation-timeline:view())`와 desktop에서만18px이며 미지원은 정지 상태입니다.
- 탭은 하나의 접근 가능한 tablist를 유지합니다. 장식용 aria-hidden 표시자는 실제 탭 크기와 좌표를 측정해240ms로 이동합니다. 기존 진행 값을 읽고 취소·재타깃하며 wrap/resize/font-ready에 즉시 재측정합니다. 설명은160ms opacity. 방향키/Home/End와 form select는 즉시 동기화합니다.
- 실제 보고서의 새 표시에만240ms 진입을 적용합니다. 반복 poll에는 재진입하지 않습니다. 결과를 읽는 도중 구조·본문을 장식 목적으로 움직이지 않습니다.

## 재질

`--glass-fill`, `--glass-line`, `--glass-highlight`, `--glass-blur`, `--elevation-1/2/3`를 light/dark별로 관리합니다. 작은 사진 제어, sticky desktop header, composer와 질문 preview에 유리 표현을 사용합니다. 보고서 읽기 표면은 불투명합니다. blur는 고정16px(작은 사진 버튼8px)이며 프레임별 filter/shadow 애니메이션은 없습니다. hover elevation은 pseudo-element opacity, 눌림은160ms transform으로 표현합니다.

`backdrop-filter` 미지원은 기본 불투명 surface입니다. `prefers-reduced-transparency`와 `prefers-contrast:more`는 불투명·선명한 테두리, forced-colors는 시스템 색/outline으로 선택을 구분합니다. reduced-motion 전환은 진행 중 WAAPI와 pointer RAF까지 취소합니다. 키보드 사용은 모션 없는 직접 조작을 우선합니다. 모바일 헤더는 sticky가 아니며 모든 메뉴를 유지합니다.

## 근거와 검증

Emil의 animate/RECIPES와 emil-design-eng 기준을 기존 native CSS/JS에 적용했습니다. 외부 참고: [Animations on the web](https://animations.dev/), [MDN animation-timeline](https://developer.mozilla.org/en-US/docs/Web/CSS/animation-timeline), [MDN backdrop-filter](https://developer.mozilla.org/en-US/docs/Web/CSS/backdrop-filter). 이 문서는 설계 계약이며 실제 화면 통과 증거는 현재 OMO attempt의 root QA에 있습니다.

실행: `node --test school/final_project/tests/studio_contract.test.cjs school/final_project/tests/studio_motion.test.cjs`. 새 검사는 모든 preset의 유효한 draft·focus, pointer 경계와 spring 반전·정착, 단일 RAF와 입력/미디어 cleanup 및 비동기 키보드 기록 복원의 즉시 표시를 확인합니다. 비제출 계약은 실제 브라우저 요청 관찰로 확인합니다. 실제 장면 위치·시각 깊이·320px touch·중간 reduced 전환·No-JS·실제 report/history는 브라우저에서 별도로 확인해야 합니다.

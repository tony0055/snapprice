> 대체됨(2026-11-08): 현재 디자인 기준은 [DESIGN.md](../DESIGN.md) 와 `static/css/preset.css`입니다. 이 문서는 이전 시트러스·SUIT 디자인의 기록입니다.

# 쇼핑 스튜디오 구현 시스템

현재 schemaVersion2 `.impeccable/design.json`은 CSS에서 추출한 보조 스냅샷입니다.

방향과 토큰은 [디자인 표준](../design-standard/README.md), 구현 값은 `static/css/studio.css`가 정본입니다. 표준 확인 화면도 동일 CSS를 사용합니다. `/compare`의 style.css는 별도 보조 화면입니다.

Hero는 왼쪽 설명·오른쪽3:2 생성 사진이며 이미지 위에 글자를 올리지 않습니다. 탭은 독립된 정상 흐름 패널의 내용과 입력 select를 동기화합니다. `workflowCopy`는 설명·경로의 유일한 JS 출처입니다. 키보드 Left/Right/Home/End와 roving tabindex를 유지합니다.

Main grid는 minmax(0,1fr)+280px, 900px 이하 workspace 한 열(사진 hero는767px), footer 아래80px+safe-area입니다. 다크 모드는 의미 색 토큰, reduced-motion과 keyboard-action은 즉시 전환합니다. 포인터 탭 설명240ms WAAPI(재선택 시 이전 모션 취소)·첫 hero 사진300ms·버튼 피드백160ms·화살표240ms, 곡선 cubic-bezier(.23,1,.32,1), transform/opacity만 전환합니다.

사용자·API 텍스트는 textContent, 링크는 자격증명 없는 http/https, same-origin과 CSRF를 유지합니다. AbortController+generation으로 이전 응답을 무시합니다. 실제 서버 보고서·미확인 조건·제휴 고지·제외 출처 수·후속 parent_run_id·기록 복원 동작을 보존합니다.

`node --test tests/studio_contract.test.cjs`는 API/입력/보안/DOM 계약을 검증합니다. 실제 렌더·응답형·상태·포커스는 root의 Ego 브라우저 QA 증거로 판정합니다. 코드 검사만으로 화면 완료를 주장하지 않습니다.

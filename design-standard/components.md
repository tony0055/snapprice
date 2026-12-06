> 대체됨(2026-11-08): 현재 디자인 기준은 [DESIGN.md](../DESIGN.md) 와 `static/css/preset.css`입니다. 이 문서는 이전 시트러스·SUIT 디자인의 기록입니다.

# 컴포넌트와 상태

- `.hero-copy` + `.hero-visual`: 실제 HTML 제목과 명시적으로 생성 이미지라고 고지한 정물 사진. 상품 추천 결과가 아닙니다.
- `.tool-tabs` + `#tool-explanation`: ARIA tablist/tabpanel, 선택 탭과 form select 동기화. Left/Right 순환, Home/End, roving tabindex. 설명과 경로는 한 패널의 normal flow에서 교체됩니다.
- `.button.primary/secondary`:48px 이상, focus-visible2px, disabled, hover/fine pointer에서 translateY(-2px) 160ms, 화살표240ms. 포인터 탭 선택은 이전 WAAPI를 cancel하고 opacity·translateY 240ms로 설명 변경을 알려줍니다. Hero 사진은 첫 등장에만300ms opacity·translateY를 사용합니다. 키보드 탭 선택 및 reduced motion은 즉시 전환합니다.
- Composer: 명시적 label·예산·작업 선택과 실제 API 실행. 미연결·진행 중 버튼 잠금을 유지합니다.
- `provider-row`, `run-stages`: 서버 상태를 텍스트와 경계선으로 표시. 퍼센트를 만들지 않습니다.
- Report/candidate/source-details: 실제 수집 결과, 가격 조건·영상 메타데이터·제외 사유·제휴 관계를 보존합니다.
- Follow-up/history: parent_run_id 연계, 새 질문의 예산 재해석, 기록 복원·삭제를 유지합니다.

용어는 ‘제품 탐색 / 리뷰 조사 / 후보 비교’, ‘조사 출처’, ‘결정 전에 확인하세요’를 일관되게 씁니다. 표준 페이지의 결과 예시는 명시적으로 컴포넌트 예시이며 실제 조사 결과로 표현하지 않습니다.

사진 hotspot은44px native button + `aria-pressed`, 질문 preview는 사진 밖 normal flow입니다. `이 질문으로 시작`은 composer의 discover draft만 채웁니다. 탭의 장식 표시자는 aria-hidden이며 기존 roving tab/selected contract를 유지합니다. 사진·header·composer의 재질 및 상호작용은 [모션·재질](motion-material.md)을 따릅니다.

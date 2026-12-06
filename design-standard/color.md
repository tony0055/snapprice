> 대체됨(2026-11-08): 현재 디자인 기준은 [DESIGN.md](../DESIGN.md) 와 `static/css/preset.css`입니다. 이 문서는 이전 시트러스·SUIT 디자인의 기록입니다.

# 색

| 역할 | 밝은 모드 | 어두운 모드 | 용도 |
| --- | --- | --- | --- |
| `--paper` | #f4f5f6 | #17191c | 페이지 |
| `--surface` | #ffffff | #202328 | 입력 표면 |
| `--ink` | #191b1e | #f0f1f3 | 제목·선택 탭·포커스 |
| `--muted` | #62666e | #a9aeb7 | 설명·메타데이터 |
| `--line` | #d7dade | #3c414a | 경계 |
| `--wash` | #e9ebee | #2b2f35 | 참고 블록 |
| `--accent` → `--yellow` | #e9ed89 | #e9ed89 | 주 행동 |
| `--on-accent` | #191b1e | #191b1e | 주 행동 글자 |
| `--error` | #a12e26 | #ffb4aa | 오류 글자 |
| `--error-surface` | #fff1ec | #392623 | 오류 배경 |

기존 `--teal`은 현재 ink의 호환 이름이며 별도 청록을 사용하지 않습니다. `prefers-color-scheme`으로 의미 역할이 바뀝니다. 대비 계산 결과는 현재 attempt의 `worker-focused-contrast.json`에 저장합니다(본문9쌍+선택/skip-link 밝은·어두운4쌍). 색만으로 상태를 전달하지 않고 단계·오류·출처에 텍스트를 붙입니다.

텍스트 선택은 `--accent` 배경 + `--on-accent` 글자, skip link는 `--ink` 배경 + `--paper` 글자를 사용합니다. 두 조합은 다크에서도 의미가 반전되지 않습니다.

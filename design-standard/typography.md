> 대체됨(2026-11-08): 현재 디자인 기준은 [DESIGN.md](../DESIGN.md) 와 `static/css/preset.css`입니다. 이 문서는 이전 시트러스·SUIT 디자인의 기록입니다.

# 글자

SUIT Variable 한 계열, `static/fonts/SUIT-Variable.woff2`, `font-display:swap`, 가변 100–900. 라이선스와 원본은 같은 fonts 폴더의 OFL 및 기존 출처 기록을 유지합니다.

| 역할 | 크기 / 행간 / 굵기 |
| --- | --- |
| Hero | clamp(42px,4.3vw,64px) / 1.14 / 600 |
| 섹션 | 36px / 1.3 / 550 |
| 보고서 | 24px / 기본 1.6 / 550 |
| 후보 | 22px / 1.4 / 550 |
| 입력 | 19px / 1.65 / 400 |
| 본문 | 16px / 1.6 / 400 |
| 도움말·라벨 | 12–14px / 1.6–1.7 / 400 |

1100px 이하는 hero clamp(36px,4.5vw,48px), 767px 이하는 clamp(36px,7.8vw,54px), 370px 이하는 36px입니다. 모바일 입력17px·섹션30px·후보20px. 제목은 ‘사기 전에, / 제대로 알아보기.’ 두 의미 단위로 나눕니다. `keep-all`과 `overflow-wrap:anywhere`를 함께 두어 한국어 단어를 우선 보존하고 긴 URL은 줄바꿈합니다. 가격은 tabular-nums입니다.

실제 UI와 확인 화면의 각 역할은 같은 selector 규칙을 사용합니다. size·leading·weight는 각각 `--display-size/--display-leading/--display-weight`, `--heading-section/--section-leading/--heading-weight`, `--heading-candidate/--candidate-leading/--heading-weight`, `--text-form/--form-leading/--body-weight`로 묶습니다. 390px에서 두 화면 모두 display36px/41.04px/600, section30px/39px/550, candidate20px/28px/550, form17px/28.05px/400을 사용합니다. 도구 제목은 별도 `--heading-tool`(30→28px), 설명 제목은 `--heading-tool-detail`(24→22px)입니다.

# 인터랙션과 재질 검증 · 2026-10-08

로컬 확인: http://127.0.0.1:5178/ . 디자인 표준: http://127.0.0.1:5178/static/design-standard.html . 공개 배포 상태를 뜻하지 않습니다.

## 적용

- 사진의 제품 선택 → 질문 미리보기 → 실제 조사 입력으로 연결합니다. 선택·호버만으로 API 조사나 결제가 실행되지 않습니다.
- 사진은 포인터에 최대3도 범위로 반응하고 멈추면 RAF를 종료합니다. 마케팅 영역은 첫 진입만, 탭 표시자는240ms, 설명은160ms로 반응합니다. 키보드 조작은 즉시 표시합니다.
- 유리 표면은 사진의 조작부·스크롤 헤더·입력부에 적용합니다. 16px 배경 흐림, 얇은 안쪽 하이라이트,3단계 그림자를 공통 토큰으로 관리합니다. 보고서는 불투명 표면에서 읽습니다.
- 기본 스크롤을 유지합니다. CSS 스크롤 타임라인은 지원 브라우저에서만 사용합니다. 투명도 감소·고대비는 불투명 표면으로, 동작 감소는 이동 없는 상태로 전환합니다.
- [재질·모션 기준](design-standard/motion-material.md), [조사 근거](MOTION-RESEARCH.md), 실제 CSS와 controller를 불러오는 표준 페이지가 구현과 연결되어 있습니다.

## 직접 확인

Ego Lite에서 포인터·클릭·스크롤·키보드를 조작하고 시간별 transform/opacity, 실제 DOM 상태와 스크린샷을 함께 확인했습니다. [현재 증거](../../.omo/evidence/ulw/snapprice-motion-20261008/G001-snapprice-is-a-polished-interactive/a1/)와 [OMO 기준](../../.omo/ulw-loop/snapprice-motion-20261008/goals.json)을 참조합니다.

| 시나리오 | 결과 |
| --- | --- |
| 제품 선택·질문 사용 | 실제 질문/예산/작업이 채워지고 입력으로 포커스. API 요청0·form submit0 |
| 포인터와 스크롤 | 시간별 회전·복귀와 섹션 opacity/transform 변화를 측정 |
| 연속 탭·Home/End | 최종 선택/설명/작업 일치. 키보드 전환 애니메이션0 |
| 키보드 기록 복원 | 실제 저장 기록7후보 복원, WAAPI 호출0 |
| 키보드→포인터 | 히어로 등장 재실행0·opacity1 |
| 이동 중 동작 감소 | inline transform 해제·computed none·running animation0 |
| 투명도 감소 | backdrop-filter none·불투명 배경 |
| 390/320px 터치 | 가로 넘침0, 제품 버튼44px, 다크 모드 선택·설명 정상 |
| 긴 실제 보고서 | 모바일 상품 사진 로드 확인. 맨 아래 콘텐츠 이후81.05px 여백 |
| JavaScript 꺼짐 | 히어로/설명 표시, 동적 제품 선택 제어는 숨김, 안내 표시 |
| 실제/표준 재질 | 유리·그림자·속도 토큰9개 값 일치, 표준 표면 선택 직접 동작 |

Ego 자동화의 포인터 명령은 일시적인 visibility 이벤트를 발생시켜, 시간 측정 중 CDP FocusEmulation을 사용했습니다. 측정 종료 후 해제했습니다. 브라우저 성능 벤치마크나 타 브라우저의 실행 결과로 확대하지 않습니다.

실제 무료 제공자로 헤드폰 조사 `ayGpbStGmB0JgEU-OsdyNw`가 완료됐습니다. 후보7개, 출처8개(사용7·제외1)를 받았습니다. 로컬 미리보기의 고정 세션 비밀값이 없어 worker reload가 기존 브라우저 세션을 끊는 것을 발견했습니다. 비공개 `.env`에 지속 값을 설정한 뒤 새 실제 조사를 실행하고, 서버 reload 이후에도 같은 기록이 복원됨을 확인했습니다. 기존 만료 세션의 기록을 복구했다고 주장하지 않습니다. 키 값은 증거·소스 지문에 포함하지 않습니다.

## 검사와 검토

`PATH="$PWD/school/final_project/.venv/bin:$PATH" python3 scripts/verify.py`: 루트5 + 서비스195 통과. `node --test school/final_project/tests/studio_contract.test.cjs school/final_project/tests/studio_motion.test.cjs`:20 통과. 두 JS syntax 검사 통과. 총220개 테스트입니다.

독립 모션 검토에서 발견한 키보드 기록의 전환, 동작 감소의 눌림 축소, 비제출 테스트의 무효 단언, 히어로 재등장을 수정했습니다. 최종 [검토](../../.omo/evidence/ulw/snapprice-motion-20261008/G001-snapprice-is-a-polished-interactive/a1/review.md)는 APPROVE입니다. 현재 파일 지문은 같은 폴더의 `source-manifest.json`에 기록합니다.

이 범위는 인터랙션과 재질 개선입니다. 공개 TLS·도메인·Docker 실행·상용 AI 비서 공식 설치 검증은 [배포 문서](DEPLOYMENT.md)의 남은 범위를 따릅니다.

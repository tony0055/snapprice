# 쇼핑 스튜디오 실행·검증

확인일: 2026-10-08. 확인 화면: http://127.0.0.1:5178/ . Ego Lite에 유지한 로컬 Gunicorn 서비스이며 공개 배포 주소는 아닙니다. 기존 키를 서버에서만 사용했고 결제·유료 전환을 하지 않았습니다.

## 실제로 실행한 흐름

- 출퇴근용 무선 헤드폰: 질문에서 15만원 상한 추출, 실제 관련 상품 6개와 후기 영상 자료 4개, Gemini 보고서. 상품 검색어와 사용 맥락을 분리해 무관한 후보를 제외했습니다. 착용감은 자료로 확인되지 않을 때 미확인으로 남깁니다.
- 조용한 무선 키보드: 10만원 상한으로 8개 후보. ‘5만원 이하로’라는 후속 질문은 앞선 맥락을 이어받고 7개 후보로 다시 좁혔습니다. 표시 상품가 비교이며 결제액 보증은 아닙니다.
- 저장: 자동 저장, 새로고침 복원, 내 조사 기록 버튼으로 동일 보고서 재열기.
- 에이전트: 설치 wheel의 실제 MCP→HTTP→기본 제공자 실행. YouTube 출처 8개·Gemini 요약, 외부 요청 세 건 모두200. 영상 시청·자막 분석은 아닙니다.
- 확인용 Gunicorn: 별도 실제 키보드 조사에서 후보7개·Gemini 요약 완료.

## 화면과 회귀

아래 통합 검증 이후 사용자가 제보한 중첩 카드·하단 여백 문제를 별도로 수정했습니다. 현재 사진 히어로,240ms 탭 전환, 반응형 디자인 표준과 최신212개 검사 결과는 [화면 개선 검증](VISUAL-VERIFICATION.md)을 따릅니다. 이 디렉터리의 이전 화면 캡처를 현재 디자인의 완료 증거로 사용하지 않습니다.

최종 명령: `PATH="$PWD/school/final_project/.venv/bin:$PATH" python3 scripts/verify.py`(프로젝트 루트), `node --test school/final_project/tests/studio_contract.test.cjs`. 루트5+서비스195+프런트11 검사 통과. CSRF/Bearer/소유자 격리·잘못된/중복/초과 JSON·0원 예산·제공자 실패·재접속·기록 삭제 등은 기능 검사와 실제 HTTP로 확인했습니다.

별도 production 모드 Gunicorn에서는 health/ready200, Secure쿠키·HSTS·잘못된Host차단, 동일DB 재시작 유지가 통과했습니다. Docker가 없어 컨테이너 빌드·실행은 검증하지 않았습니다.

## 증거와 한계

원본 증거: [현재 실행 디렉터리](../../.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/). `live-calls.json`, `live-browser.md`, `agent/mcp-live-summary.json`, `root-verification.log`, `root-frontend-tests.log`, `design-verdict.md`, `source-manifest.json`, `cleanup.json`을 참조합니다. 초기 실패 기록은 삭제하지 않고 최종 성공과 구분합니다. Git 저장소가 아니므로 커밋·푸시 대신 파일 SHA-256 명세를 남깁니다.

공개 도메인/TLS, Docker 기동, 운영 백업 복구, 상용 비서의 공식 설치·제휴, 주문·결제는 수행하지 않았습니다. 공개 쿠팡 프록시에는 SLA가 없고 무료 API는 할당량이 있습니다. 추천 정확도·전체 시장 최저가·토큰 절감 우위는 아직 측정하지 않았습니다. [배포 조건](DEPLOYMENT.md), [조사 근거](RESEARCH.md), [제품 전략](STRATEGY.md)을 참조합니다.

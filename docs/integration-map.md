# 배포·수집·경보 연동 경로

앱이 경보 규칙의 원본을 관리한다. Manager는 배포된 버전을 확인한 뒤 중앙 수집과 규칙 평가를 연결한다.

| 경계 | 확인 위치 | 확인할 동작 |
|---|---|---|
| 소비 범위 | [kor-travel-common.lock.json](../kor-travel-common.lock.json) | 패키지 버전과 잠금 파일 경로를 대조한다. |
| API | [backend/src/kor_travel_docker_manager/main.py](../backend/src/kor_travel_docker_manager/main.py) | 잘못된 입력의 응답과 공개 필드, 관리자 권한을 확인한다. |
| 관리 화면 | [frontend/src/app/layout.tsx](../frontend/src/app/layout.tsx) | 세션 변경 후 이전 데이터가 남는지 확인한다. |
| 배포 대상 | [config/docker-targets.yml](../config/docker-targets.yml) | 예약 상태와 실행 주체가 둘 이상 생기지 않는지 확인한다. |
| 검사 | [.github/workflows/common-adoption.yml](../.github/workflows/common-adoption.yml) | 공용 검사기의 고정 리비전과 이 저장소의 실제 검사 범위를 확인한다. |

## 공용 패키지를 갱신할 때

Common의 `docs/evidence/releases/frontend-artifact-update.md`에 따라 제작 커밋과 카탈로그 커밋을 구분한다. 산출물의 SHA-256과 npm 잠금 파일의 무결성 값을 각각 대조한다.
`tools/update_frontend_artifacts.py`의 기본 실행으로 변경 계획부터 확인한다. 이 저장소의 대상 인자는 `--frontend frontend`이다.
프런트 잠금과 백엔드·Dagster 호스트의 Python 제약 파일은 따로 검사한다. 관리 대상 앱의 잠금 파일은 이 검사 범위에 들어가지 않는다.

| 대조 대상 | 확인 위치 |
|---|---|
| 프런트 선언 | [frontend/package.json](../frontend/package.json) |
| npm 잠금 | [frontend/package-lock.json](../frontend/package-lock.json) |
| 산출물 기록 | [docker/dagster-host/vendor/common-source.json](../docker/dagster-host/vendor/common-source.json) · [frontend/common-artifacts.json](../frontend/common-artifacts.json) |
| Python 잠금과 제약 | [backend/constraints.txt](../backend/constraints.txt) · [docker/dagster-host/requirements.txt](../docker/dagster-host/requirements.txt) |
| 프런트 정책 호출과 `common-ref` | [common-frontend-policy.yml](../.github/workflows/common-frontend-policy.yml) |
| 본문·보조문과 페이지 배경의 대비 | [frontend/tokens.css (theme)](../frontend/tokens.css) |

1. [채택 명세](../kor-travel-common.lock.json)의 종류·경로·범위를 [채택 검사](../.github/workflows/common-adoption.yml)의 `--lock` 순서와 대조한다. 정책 호출 SHA와 해당 `common-ref`를 맞추고 별도 체크아웃에 `tools/consumer_adoption.py`가 있는지 확인한다.
2. Common #286 검사기는 `--palette`에 지정한 색상 두 쌍과 `--ux`의 변경분을 검사한다. Common `docs/standards/ux-guide.md` UX-G9에 따라 실제 화면에서 키보드 이동과 초점 표시도 확인한다.
3. 운영 정보 가림은 [저장소 도구](../.github/workflows/common-adoption.yml)의 docs-check에서 `docs` 범위를 확인한다. Common #286은 문서 링크 전체와 변경 문서의 새 가림 대상을 따로 검사한다.
4. 워크플로 버전 정책은 소비자 루트에서 Common의 `tools/check_versions.py`에 `. --manifest kor-travel-common.lock.json`을 넘겨 별도로 확인한다. 루트 경로를 생략하면 엄격 검사 범위가 달라진다.
5. [OpenAPI 검사](../.github/workflows/ci.yml)와 [경보 규칙 검사](../.github/workflows/prometheus-rules.yml)의 [규칙 설정](../prometheus-rules-lint.toml)은 별도로 확인한다. 채택 명세만으로 API 응답이나 경보 규칙을 검증할 수 없다.

### 관리자 설정과 접근성

[설정 화면](../frontend/src/components/AdminSettingsPanel.tsx)

Common #286과 #288은 UI 1.7.3·Python 1.9.2 통합 발행본에 함께 포함된다. 설정 구역은 Common `packages/ui/README.md`의 ‘관리자 설정 구역’을 따른다. `SettingsWorkspace`에는 권한과 표시 조건을 확인한 구역만 전달한다.

| 앱 내 경로 | 구역과 접근 조건 |
|---|---|
| [/](../frontend/src/app/page.tsx) | 대시보드에서 설정을 선택하면 대화상자가 열린다. 별도 설정 URL 없이 `credentials`에 공개 키와 비밀번호, `audit`에 로그인 기록을 둔다. `checks`는 관리자만 볼 수 있다. |

세션 키 또는 편집 권한 변경 시 패널 내부 상태를 폐기한다. 읽기 세션도 공개 키 목록을 조회하지만 쓰기는 관리자만 가능하다. 비관리자에게 `audit`은 안내만 표시하며 기록을 요청하지 않는다. 비밀번호 변경은 기존 `/api/v1/admin/password` 계약을 유지한다. Docker 점검은 관리자 버튼을 누를 때만 실행한다.

공개 키와 감사 기록의 조회 오류는 각각 다시 시도한다. 같은 세션의 감사 재조회가 실패하면 직전 기록을 유지한다. 로그인·로그아웃 이외의 이벤트가 섞이면 기존 시간순 카드로 모두 표시한다. 배포 상태와 버전 고정 패널의 새로고침은 설정 저장이나 작업 실행과 별개다.

[화면 오류 패널](../frontend/src/components/layout/AppErrorPanel.tsx)은 복구 방법을 결정한 뒤 표시용 상세 정보만 가린다. 화면 복구와 설정 조회 재시도는 별개다.

[서버 점검 시험](../backend/tests/test_admin_api_checks.py)에서 허용된 작업과 거부 응답을 대조한다. Docker 점검은 관리자 전용이다. 조회자와 운영자는 403을 받아야 한다.

[화면 회귀 시험](../frontend/src/components/AdminSettingsPanel.test.tsx) · [지표 차트의 행별 시간 선택](../frontend/src/components/MetricChart.tsx) · [대시보드 호출부](../frontend/src/components/DashboardClient.tsx) · [버전 고정](../frontend/src/components/RuntimePinPanel.tsx) · [배포 상태](../frontend/src/components/SourceStatusPanel.tsx)

같은 화면에서 표시할 구역이 둘 이상이면 이동 버튼으로 초점을 옮긴다. 주소와 입력값은 유지한다. 구역이 사라지면 남은 허용 영역으로 초점을 복구하며 설정 밖의 초점은 가져오지 않는다.

좁은 화면에서는 공개 키 행마다 열 이름과 폐기 대상을 확인한다. 폐기 확인을 취소하면 해당 버튼으로 초점이 돌아와야 한다.

Common `docs/standards/admin-console.md` AC-12·17에 따라 역할 응답이 잘못되면 쓰기를 잠그고 안내한다. 조회 재시도는 저장·삭제·점검을 재실행하지 않는다. 실행 권한은 서버에서 다시 확인한다.

# CLAUDE.md — 프로젝트 컨텍스트

## 2026-11-20 — 실제 사용 전체 Python 의존성과 오프라인 설치 버전 고정

- backend의 실제 runtime/dev 교집합40종을 `backend/constraints.txt`로 고정한다. 직접/개발 선언16종과 CI pytest9.2.0·Ruff0.17.6도 맞춘다. 사용하지 않는 패키지는 설치 대상으로 추가하지 않는다. 기존 frontend/Common 정본·SDK 동작과 Map 구동부는 유지한다.
- 정상 installer는 같은 constraints로 오프라인 pip26.3 bootstrap과 backend를 설치한다. 기존 `pip check` 뒤 실제 설치 교집합과 직접 source exact 버전을 검사하여 fresh/cached 모두 activation 전에 오래된 전이 버전이나 source/constraint 모순을 거절한다. websockets12는17.4로 정렬한다. installer의 기존 root/G/설치·복구 계약과 offline wheelhouse 절차는 유지한다.
- 이전625 runtime block은 유효하지만 오래된 anyio와 source/constraint 모순2건을 통과시켜 신규 회귀에서 RED였다. 수정 후 실제 pip/metadata를 쓰는 installer·wheelhouse·Pinvi core163건(28.56초), 기존 API/WebSocket154건(10.26초), Ruff·설치41종 pip check와 중앙 source/설치 교집합 검사76판정0실패가 통과했다. 실제 양 호스트 정상 설치·public 로그인/조회/로그아웃 검증과 일반 CI는 별도 수용 항목이며 로컬 테스트만으로 운영 반영을 주장하지 않는다.

## 2026-11-20 — Pinvi core의 기존 이미지 바인딩 순서 수정

- ui-only CURRENT의 API/CS Compose tag가 로컬에 없어 dry-run에서 ImageNotFound가 난 실제 경로를 재현했다. 기존 pair/current 검증으로 확정한 ID를 baseline 조회 전에 바인딩한다.
- 태그 부재 dry-run/confirm 2건 RED 후 Pinvi 전체53건 PASS와 pair/live drift 거절을 검증했다. 원래 source/native/quiet/schema/Map·UI·pin 보존 및 rollback 검사는 유지한다. 설치·운영 결과는 source 수정과 구분한다.

## 2026-11-20 — Pinvi API·CS core 후보 adapter

- 기존 apply-core-candidate에 Pinvi 두 역할을 추가하고, ui-only CURRENT를 dry-run에서 보존한 뒤 실제 health 뒤만 ui+core를 발행한다. Map·UI·공유 daemon과 과거 pair/pin 기록은 유지한다.
- 새 집중50건, 기존 Geo/UI/CLI 회귀와 Transport/Weather/registry/state 회귀를 검증했다. 실제 root/SDK 적용은 새 merged wheel의 정상 설치와 기존622 작업 종료 뒤다.
- 계약·최초 lease 준비·실패 복구는 docs/service-current-release.md의 Pinvi 절을 따른다. Backend 의존성·frontend 산출물·워크플로 순서는 바꾸지 않는다.


## 2026-11-20 backend app 스택 source 후속

- backend/pyproject.toml exact 선언과 기존 trusted installer의 표준 pip check·설치 버전 읽기를 추가한다. fresh/cached 모두 검사하며 미사용 driver/Common·새 lock은 추가하지 않는다.
- 새 독립 resolver와 집중346건 PASS. required 공통 app profile job은 공개된 frozen 후보에 결박했다. 생산자 main 편입·정확 CI·검토·병합은 후속이다. 운영622 root/진행 중 SDK·frontend7f07은 이 source 작업에서 변경하지 않는다.
- 소비/새 wheelhouse/실패 경계는 docs/prod-deployment.md의 애플리케이션 의존성 절이 정본이다.


## 2026-11-20 Geo API/CS 후속

- source: 기존 core CLI의 Geo typed adapter. 역할은 API/CS 둘뿐이며 UI·Map·schema 불변, 외부 Geo instigator lifecycle은 SDK에 복제하지 않는다.
- 새31건+기존 영향 Transport/Weather/CLI 합계213 PASS(로컬 timeout sleep 가상 시계), 운영 적용/설치는 미실행이다. 계약·실패 복구 경계는 docs/service-current-release.md의 Geo 절을 따른다.
- 정확 CI·부모1/독립1검토 뒤 병합하고, 기존 SDK621 작업 종료 후 normal 설치한다. Geo GDAL cache 변경과 함께 최종 normal API/CS를 한 번 빌드한다.


이 파일은 에이전트(Claude Code, Antigravity, Codex 등)가 세션 시작 시 가장 먼저 읽는 컨텍스트 문서다.

## 프로젝트 현황 (2026-08-25)

PinVi 구동에 필요한 공용 PostgreSQL/PostGIS instance, RustFS, `kor-travel-geo`, `kor-travel-concierge`, `kor-travel-map`, PinVi Docker 컨테이너 구동 관리 및 상태 모니터링 관리 소프트웨어다.
현재 FastAPI API, Next.js 대시보드, Python CLI, 설정 파일 기반 Docker target registry가 구현되어 있다.

현재 코드에는 FastAPI API, Next.js 대시보드, `ktdctl` CLI, 설정 파일 기반 target registry,
공용 PostgreSQL instance와 RustFS를 포함한 Compose 관리가 구현되어 있다. PostgreSQL은
loopback 전용 공용 instance `kor-travel-shared-postgres`(`11000`) 하나이고 Geo·Concierge·
Map(ADR-53)·PinVi·weather·transport가 그 안의 자기 database를 쓴다. 옛 프로젝트별 전용
instance(`12500`/`12600`/`12700`/`12800`)는 퇴역했고 통합 `5432` instance도 없다.

C6c production은 일반 runtime mutation을 차단하고, host-wide lock을 소유하는 pinned
workflow만 Map·PinVi 일곱 runtime을 같은 generation으로 다룬다. 비운영 환경의 배포는
`pinvi-pair rebuild-pinned --confirm`으로 제한된다(ADR-51 마이그레이션 전진 — DB 보존,
파기는 `--restart`뿐). 배포 진행의 authority는 state root의 `deploy-status.json` 하나이고,
rebuild와 M05가 함께 읽는다(v6 pinned generation manifest는 ADR-51 D-2에서, v8 rebuild journal은
B3에서 쓰기·코드째 지웠다). **어느 source revision으로
재구축할지는 root 소유 runtime pin registry가 소유한다**(ADR-40). 설치본에
`pinvi-pair capture`가 보이면 과거 v4 명령이므로 실행하지 말고, 정확한 merged trusted
Manager release를 먼저 설치한다. 독립적인 `ktdctl db-backup`과 `GET /api/v1/backups`는
전용 PostgreSQL backup primitive다.

pinned revision은 더 이상 소스코드 상수가 아니다. `ktdctl pin show/verify/rotate`가
정본 인터페이스이고, terminal(재시도 금지) 판정을 받은 pinset은 `rebuild-pinned`가
mutation 이전에 거부한다 — 해소 경로는 새 revision으로의 회전뿐이다. 계약과 운영 절차는
`docs/docker-management.md` 5.1과 `docs/prod-deployment.md` 2.1을 정본으로 본다.

Manager는 Map API의 destructive/features route를 production에서 literal `true`로 명시 승인하고,
read/cancel principal은 Map API와 PinVi API에만 격리한다. Map UI는 `/ops/datasets` 기준의
login/protected/logout lifecycle, PinVi login은 HTTP route chunk와 hydrated form의 분리된
smoke 계약을 사용한다. PR #73의 content-addressed reference는 active/rollback image 세대를
보존하고 배포 commit 뒤 불필요한 reference를 정리한다.

2026-07-26 C7 공식 gate에서 read-auth `7/7`, KMA active/cap/empty 각 `2/2`,
schedule-write `2/2`, POI-cache-causal `2/2`, `BLOCKED` 0건과 상태 복구를 확인했다.
2026-07-27 compatible-pair에서도 C6c principal smoke와 targeted live, active/rollback
reference 가용성과 cleanup을 확인했다. T-037/038/039/040/041은
`docs/tasks-done.md`로 이관됐다.

현재 active release task는 T-VN-41-F1D-H300이다. Map은 이전 revision 복구와 in-place upgrade를
사용하지 않고 application head `300`을 새 baseline으로 삼는다. exact Map commit의 sealed paired
candidate가 API·Dagster image와 application contract를 제공하고, Manager는 Map UI와 PinVi
API·Web·Dagster 네 image만 build한다. 배포 기록은 `deploy-status.json` 하나이고 generation
manifest·resume journal은 없다 — ADR-51 뒤 배포는 DB를 보존한 채 멱등 one-shot으로 head까지 전진하고 exact running image를
검증한다(`--restart`만 세 DB를 새로 만든다). 다음 gate는 전문 적대 리뷰 2건, n150 `rebuild-pinned --confirm`과
live UI/PinVi acceptance이며, **재구축 전에 `ktdctl pin verify`가 0을 반환해야 한다** —
2026-08-28 기준 동봉 seed의 현재 pinset은 terminal이라 회전이 선행되어야 한다.

T-047은 production compatible-pair readiness를 frozen canonical resolved Compose와 정렬한다.
활성 healthcheck service는 `running + healthy`, healthcheck가 없거나 명시 비활성화된 service는
`running`을 요구한다. service별 예외 목록과 가짜 probe는 금지하며, malformed 계약과 선언된
healthcheck의 비정상 상태는 mutation 전에 fail-close한다. `ps --all`의 service별 record와
canonical scale/replica/container name은 exact singleton이어야 한다.

- **Backend**: Python FastAPI 기반 (`backend/`)
- **Frontend**: Next.js 14+ TypeScript 기반 (`frontend/`)

## 설계 원칙 — 과결박 금지 (ADR-50)

**보안모델도, Manager가 이미지를 만들어 map · geo · pinvi · concierge · weather ·
transport를 올리고 이미지 간 정합성을 맞추는 구조도, 과결박 없이 단순하게 간다.**
정본은 `docs/decisions.md` ADR-50, 실무 규칙은 `AGENTS.md` §과결박 금지.

위 "프로젝트 현황"에 적힌 pinned generation · deploy status · runtime pin registry ·
healthcheck fail-close 같은 기존 결박은 **현재 상태의 서술이지 확장하라는 지시가 아니다.**
새 검사기·게이트·봉인·attestation을 더하는 방향이 아니라 걷어내는 방향이 기본값이다.
단, 동작 중인 보장을 조용히 없애지 말고 무엇을 잃는지 밝히고 사용자 판단을 받는다.

## 디렉토리 구조

```
/mnt/f/dev/kor-travel-docker-manager/
├── backend/            # FastAPI 백엔드 (Python 3.11+, Poetry)
│   ├── src/            # 백엔드 소스코드
│   └── tests/          # 백엔드 단위/통합 테스트
├── config/             # Docker target alias, 의존 순서, 초기화 step 설정
├── deploy/             # 호스트 프로비저닝 자산 (systemd-tmpfiles 유닛 등)
├── frontend/           # Next.js 프론트엔드 (React, TS, Tailwind, Shadcn)
│   ├── src/app/        # App Router 및 페이지
│   └── src/components/ # UI 컴포넌트
├── docs/               # 아키텍처 및 의사결정 문서
├── docker-compose.yml  # 전용 PostgreSQL/RustFS 및 앱 서비스 로컬 구동 Compose 파일
├── AGENTS.md           # 에이전트 협업 정책 및 한글 언어 규정
├── SKILL.md            # 에이전트 매뉴얼 및 명령어 세트
└── CLAUDE.md           # 본 파일 (세션 상태 관리)
```

## 로컬 개발 및 빠른 검증 명령

아래 개발/검증/Docker/서버/버전 관리 명령은 WSL을 포함한 Linux shell에서 실행한다. `git`과 CodeGraph도 Linux에서만 실행하며, Playwright E2E는 우선 n150 Linux 운영 환경에서 실행하고 불가능할 때만 Windows 호스트 실행을 예외로 허용한다.

### 백엔드 (FastAPI)
```bash
# 의존성 설치 (Poetry)
cd /mnt/f/dev/kor-travel-docker-manager
cd backend
poetry install

# 린팅 및 포맷팅 (Ruff)
poetry run ruff check .
poetry run ruff format .

# 백엔드 실행
poetry run uvicorn kor_travel_docker_manager.main:app --host 0.0.0.0 --port 12901 --reload
# 또는 수동 가상환경: PYTHONPATH=src ktd_venv/bin/python -m uvicorn kor_travel_docker_manager.main:app --host 0.0.0.0 --port 12901 --reload

# 테스트 실행
poetry run pytest

# 개발 의존 Docker 실행
poetry run ktdctl srv --build
# 짧은 별칭: db, storage, gra, cadv, prom, geo, conc, map, pinvi, srv
# gra/cadv/prom은 Grafana 12104, cAdvisor 12103, Prometheus 12102를 분리 실행(ADR-48, storage 대역 안)
# geo target은 kor-travel-geo API 12501, Web UI 12505까지 포함
# conc target은 kor-travel-concierge API/MCP/Web UI를 포함하고, map target은 kor-travel-map API/Dagster/Web UI까지 포함
```

### 프론트엔드 (Next.js)
```bash
# 의존성 설치 (npm)
cd /mnt/f/dev/kor-travel-docker-manager
cd frontend
# 저장소 .nvmrc의 Node 26.13.1을 선택한 개발 shell에서 실행
npm install --global "$(node -p 'require("./package.json").packageManager')"
npm ci --engine-strict

# 타입 체크
npm run type-check

# 린팅
npm run lint

# 프론트엔드 실행
npm run dev

# 빌드 검증
npm run build
```

## 작업 후 의무사항

1. `docs/journal.d/<브랜치>.md` 새 조각 추가
2. `docs/tasks.md`의 태스크 상태(T-NNN) 갱신
3. 새로운 주요 아키텍처 결정이 있을 시 `docs/decisions.md`에 ADR 문서 추가
4. PR 작성 또는 변경 내용 완료 시 fast lint 및 build 통과 확인
5. Docker 관리 기능 변경 시 `docs/docker-management.md`와 CLI/API target 정의 동기화

## 작업 기록과 인계

[작업 기록 규칙](docs/journal-guide.md)에 따라 먼저 `python3 ../kor-travel-common/tools/fragments.py --config docs/fragments.toml print journal`과
`docs/resume.md`를 함께 읽는다. 일반 PR은 `docs/journal.d/<브랜치>.md`에 새 조각을 추가한다.
브랜치의 `/`는 `-`로 바꾸고 후속 작업은 `- 다음:`에 쓴다. `docs/journal.md`는 접기 PR에서만,
`docs/resume.md`는 접기 또는 소유자 우선순위 변경 때만 갱신한다.

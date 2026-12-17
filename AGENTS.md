# AGENTS.md

## Think Before Coding

- 요청이 모호할 때는 해석을 조용히 정하지 말 것
- 중요한 가정은 숨기지 말고 드러낼 것
- 해석에 따라 구현 방향이 크게 달라지면 그 차이를 먼저 표면화할 것
- 안전하게 진행하기 어려울 정도로 혼란스러우면 추측하지 말고 확인할 것

## Simplicity First

- 요청을 완전히 해결하는 최소한의 코드만 작성할 것
- 요청되지 않은 기능을 추가하지 말 것
- 일회성 용도를 위해 추상화를 만들지 말 것
- 구체적인 필요 없이 설정 가능성이나 유연성을 늘리지 말 것
- 구현이 문제에 비해 커졌다고 느껴지면 줄일 것

## 과결박 금지 — 보안모델·이미지 정합성 (ADR-50)

위 "Simplicity First"가 코드 크기에 대한 것이라면, 이것은 **설계 결박의 개수**에 대한
상시 원칙이다. 정본은 `docs/decisions.md` ADR-50.

- 보안모델은 단순하게 간다 — role 분리·상호 배타 게이트·봉인 digest·attestation
  체인을 겹겹이 쌓지 않는다. 단일 scoped 주체(geo 패턴)가 기본형이다.
- Manager가 이미지를 만들고 map · geo · pinvi · concierge · weather · transport를
  올려 **이미지 간 정합성을 맞추는 구조도 같다** — pinset 해시 계약·교차 저장소
  revision 핀·journal phase 게이트·receipt/permit 체인을 더 늘리지 않는다.
- 새 검사기·게이트·봉인을 붙이고 싶으면 먼저 멈추고, 그것 없이 성립하는 더 단순한
  설계를 먼저 본다. 추가한다면 무엇을 막는지와 **어떤 실패 모드를 새로 만드는지**를
  같이 적는다.
- 걷어내는 방향이 기본값이지만, 동작 중인 보장을 조용히 없애지는 않는다 — 무엇을
  잃는지 명시하고 사용자 판단을 받는다.

이 원칙이 나온 이유는 이론이 아니라 실측이다: 소비된 pinset 재회전 차단으로 인한
영구 고착, 봉인된 실패 메시지가 원인을 가린 진단 불가, `.env` 해시 게이트의 영구
고착, 4겹 중첩 해시의 연쇄 재봉인, role 하나 합치자 무효화된 상호 배타 게이트 35개+,
PinVi M05의 half-cutover 결함 다섯 — 전부 ADR-50에 근거와 함께 적혀 있다.

## Surgical Changes

- 요청을 처리하는 데 필요한 코드만 변경할 것
- 작업이 요구하지 않으면 주변 로직까지 다시 쓰지 말 것
- 관련 없는 코드의 포맷, 이름, 스타일을 건드리지 말 것
- 사용자가 더 넓은 변경을 원한 것이 아니라면 기존 패턴을 맞출 것
- 관련 없는 문제를 발견하면 패치에 섞지 말고 따로 언급할 것

## Goal-Driven Execution

- 모호한 요청을 구체적이고 검증 가능한 결과로 바꿀 것
- 버그 수정은 재현 없이 바로 신뢰하지 말 것
- 리팩터링은 동작 보존을 전제로 전후 기대를 확인할 것
- 넓고 막연한 점검보다 목적이 분명한 검증을 선호할 것
- 완전한 검증이 불가능하면 무엇이 아직 미검증인지 밝힐 것

## Practical Bias

- 비단순 작업에서는 성급함보다 신중함을 우선할 것
- 변경 내역은 리뷰 가능한 범위와 요청 범위에 가깝게 유지할 것
- 아주 단순하고 명백한 한 줄 작업은 과하게 무겁게 다루지 말 것

## 라이선스

자체 작성 코드의 기본 라이선스는 [GPL-3.0-or-later](LICENSE)다. [기존 MIT 허가와 외부 고지](THIRD_PARTY_NOTICES.md), 원본 파일의 저작권·허가문은 그대로 보존한다.

## 문서 언어 정책

이 저장소의 **모든 Markdown 문서는 한글로 작성한다**. 예외 없음. `README.md`, `CHANGELOG.md`도 본문은 한글이다.

다음 항목만 영어를 유지한다 — 한글로 옮기면 의미가 변하거나 정확성이 깨지기 때문:

- **코드 식별자**: 함수/클래스/변수/타입/엔드포인트 이름 (예: `DockerService`, `get_container_status`, `/api/containers`).
- **명령어와 경로**: `npm run dev`, `poetry run uvicorn`, `f:\dev\kor-travel-docker-manager\backend`.
- **외부 공식 용어**: Docker, PostgreSQL, PostGIS, RustFS, FastAPI, Next.js, TanStack Query, Tailwind CSS, Shadcn UI.
- **표준 keyword**: ADR, CHANGELOG, semver 라벨.
- **shell 출력 / 로그 예시**: 그대로 캡처한 문자열은 보존.

설명 문장, 절제목, 표 column 헤더, ADR 본문, 빠른 시작 가이드, 일지 항목은 한글로 적는다. 새 문서를 만들 때 영문 초안을 두지 않는다 — 처음부터 한글로 쓴다.

---

## 역할

이 저장소(`kor-travel-docker-manager`)는 PinVi 서비스 구동에 필요한 기반 인프라(PostgreSQL, RustFS 등)의 Docker 컨테이너 구동 관리 및 상태 모니터링을 담당하는 소프트웨어다.

- **Backend**: Python FastAPI 기반으로 구성되어 로컬 Docker 데몬과 상호작용하여 상태를 체크하고 제어한다.
- **Frontend**: Next.js (React), zod, react-hook-form, tanstack query, tailwind css, shadcn ui 기반의 대시보드 웹이다.

공용으로 사용하는 데이터베이스 및 파일 스토리지 인프라를 안정적으로 통합 관리하는 것이 목적이다.

---

## 식별자 (혼동 방지)

| 항목 | 값 |
|------|----|
| GitHub 저장소 이름 | `kor-travel-docker-manager` |
| Backend 기술 스택 | Python 3.11+, FastAPI, Docker SDK, Pytest, Ruff, Mypy |
| Frontend 기술 스택 | Next.js 14+ (App Router), TypeScript, Tailwind CSS, Shadcn UI, TanStack Query |
| DB 서비스 정보 | PostgreSQL / PostGIS 5개 — `kor-travel-geo-postgres`:**12500**(`kor_travel_geo`, `kor_travel_geo_dagster`, ADR-45 cutover 완료 전까지는 이 instance가 활성, 완료 후에는 롤백 보관용) · `kor-travel-concierge-postgres`:**12600**(`kor_travel_concierge` — ADR-44 cutover가 2026-09-19/20에 끝나 지금은 **롤백 보관용**이고 앱은 쓰지 않는다) · Map 전용 instance(옛 **12700**)는 ADR-53으로 **퇴역**(`kor_travel_map`·`kor_travel_map_dagster`는 공용 instance로 이전, PGDATA는 롤백용으로 보존) · `pinvi-postgres`:**12800**(`pinvi`, `pinvi_dagster` — ADR-46 이후 **롤백 보관용**이고 앱은 쓰지 않는다) · `kor-travel-shared-postgres`:**11000**(`kor_travel_concierge` — concierge 전용 role, ADR-44 cutover 완료로 **현재 활성**; `kor_travel_geo`/`kor_travel_geo_dagster` — geo 전용 role `kor_travel_geo_app`, ADR-45 cutover 완료 후 활성(instance/role/database는 이미 존재, DSN 전환은 별도 단계); `pinvi`+`pinvi_dagster` — ADR-46, 데이터 보존 없이 fresh 구성으로 이전해 **현재 활성**. 새 프로젝트 합류 절차는 `docs/shared-postgres-onboarding.md`; Map의 두 DB도 ADR-53으로 여기 산다 — Map은 db-init이 없고 재구축이 instance admin으로 fresh bootstrap한다). concierge(ADR-44)·geo(ADR-45)·PinVi(ADR-46)·Map(ADR-53)은 공용 instance(`:11000`)로 이전한다. 다섯 다 loopback 전용. 통합 instance(5432)는 2026-08-17 폐지(ADR-37) — **`5432`를 듣는 것은 없다**. |
| 파일 스토리지 정보 | RustFS (기본 host 포트: 12101 / 콘솔 host 포트: 12105) |
| 관측 서비스 정보 | Grafana `kor-travel-grafana`: 12104 / cAdvisor `kor-travel-cadvisor`: 12103 / Prometheus `kor-travel-prometheus`: 12102 / Prometheus 읽기 전용 질의 gateway `kor-travel-prometheus-query-gateway`: 12107(ADR-73 — 앱 운영 콘솔용) / node_exporter `kor-travel-node-exporter`: 12106(호스트 측 stack, 두 호스트) (ADR-48로 `gra`/`cadv`/`prom` 자신의 100단위 대역이 아니라 `storage` 대역 안으로 재배치, `docs/ports.md` 참고) |
| 지오코더 서비스 정보 | `kor-travel-geo` API `kor-travel-geo-api-latest`: 12501 / Web UI `kor-travel-geo-ui-latest`: 12505 |
| Concierge 서비스 정보 | `kor-travel-concierge` API `kor-travel-concierge-api-latest`: 12601 / MCP `kor-travel-concierge-mcp-latest`: 12602 / Web UI `kor-travel-concierge-ui-latest`: 12605 |
| Map 서비스 정보 | `kor-travel-map` API `kor-travel-map-api-latest`: 12701 / Dagster `kor-travel-map-dagster-latest`: 12702 / Web UI `kor-travel-map-ui-latest`: 12705 |
| PinVi 서비스 정보 | PinVi API `pinvi-api-latest`: 12801 / Web UI `pinvi-web-latest`: 12805 |
| Manager 포트 정보 | Backend API `12901`, Dashboard Web `12905` |
| Docker target 별칭 | `db`, `storage`, `gra`, `cadv`, `prom`, `geo`, `conc`, `map`, `pinvi` (`srv`, `main`은 `pinvi` 별칭) |

---

## 개발 환경 정책

개발 환경은 Linux 기반이며, Windows 호스트에서는 WSL (Windows Subsystem for Linux)을 사용한다. 개발, 검증, 버전 관리, CodeGraph 인덱싱은 모두 Linux 환경에서 수행한다.

- **명령 실행 위치 강제**:
  - `git` 관련 명령(`git status`, `git fetch`, `git switch`, `git add`, `git commit`, `git push` 등)은 WSL을 포함한 Linux shell에서만 실행한다.
  - `python`, `poetry`, `pip`, `node`, `npm`, `docker`, `docker compose`, `ktdctl`, `ruff`, `pytest`, 빌드, 서버 실행, 파일 검색 등 모든 개발/검증 명령도 Linux shell에서만 실행한다.
  - CodeGraph 인덱스 생성/동기화(`codegraph init -i`, `codegraph sync`)도 Linux shell에서만 실행한다. 과거 인덱스 작업을 재수행하거나 복구할 때도 Windows에서 실행하지 않는다.
  - Playwright E2E는 우선 n150 Linux 운영 환경에서 실행한다. n150에서 브라우저/그래픽/권한 문제로 실행이 불가능한 경우에만 Windows 호스트 실행을 예외로 허용하고, 그 사유를 작업 기록에 남긴다.
  - 문서 예시에서 Windows 경로(`F:\...`)가 나오면 Linux 경로(`/mnt/f/...`)로 변환해 실행한다.

- **에이전트별 고정 worktree**:
  - Google Antigravity: `F:\dev\kor-travel-docker-manager-antigravity`
  - Claude Code: `F:\dev\kor-travel-docker-manager-claude`
  - ChatGPT Codex: `F:\dev\kor-travel-docker-manager-codex`
- Linux shell에서 각 worktree의 `/mnt/f/...` 경로로 진입해 `git fetch` 후 `git switch -c agent/<topic> main`으로 새 브랜치를 따서 작업한다.
- CodeGraph 인덱스는 각 worktree에서 최초 1회 `codegraph init -i`로 생성한 후, 작업 시작 시 `codegraph sync`를 수행한다. `.codegraph/`는 gitignore 대상이다.

작업 전에 반드시 다음을 읽는다:
1. `CLAUDE.md` — 현재 작업과 잔존 부채
2. `SKILL.md` — DO NOT 룰, 빠른 시작, 도메인 어휘
3. `docs/architecture.md` — 백엔드 + 프론트엔드 + Docker 구조 설계
4. `docs/decisions.md` — ADR 기록
5. `docs/tasks.md` — 백로그 작업 추적
6. `docs/deploy-runbook.local.md` — (있으면) prod 배포/운영에서 반복된 실수와 민감 접속 정보 정본 런북. `*.local.md` gitignore 대상이라 git으로 전파되지 않으므로 **각 worktree에 수동 복사**해 둔다. prod 배포·운영 작업 전 필독.

---

## prod 배포 & 보안 감사

**prod(n150) 배포 절차·접속·반복 함정의 정본은 `docs/deploy-runbook.local.md`** (gitignore된 로컬 전용, 민감정보 포함)에 있다. 배포 전 반드시 읽고, 특히 **배포 후 공개도메인 브라우저 로그인→로그아웃 전환 검증**을 빼먹지 않는다. (이 런북은 커밋되지 않으므로 각 git worktree에도 같은 경로로 복사해 둔다.)

### remote 푸시 전 보안 감사 (필수 절차)

`git push` / PR 생성 직전에 아래를 수행한다(WSL bash). **하나라도 걸리면 푸시 중지** 후 원인 제거.

1. **스테이징 파일 점검**: `git diff --cached --name-only`에 `*.local.md`, `.env`(`.env.example` 제외), `.env.production`, `prod-access*`, `docker-compose.override.yml`, 키/시크릿 파일이 **없어야** 한다.
2. **diff 비밀 스캔**: 커밋 대상 diff에서 일반 비밀 패턴을 검색한다(이 파일은 커밋되므로 **여기에 실제 호스트/도메인/비밀번호 같은 구체 값을 적지 않는다**).
   ```bash
   git diff --cached -U0 | grep -nEi '(api[_-]?key|secret|password|passwd|token|pbkdf2_sha256|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY)' && echo '⛔ 의심 항목 발견 — 푸시 중지' || echo '✅ 일반 비밀 패턴 없음'
   ```
   - 매칭이 나오면 placeholder인지 실제 값인지 확인하고, 실제 값이면 제거하거나 `.local`/`.env`로 옮긴다.
   - **프로젝트별 민감 문자열**(prod 호스트 IP·도메인·SSH 사용자·관리자 비밀번호 등)은 `docs/deploy-runbook.local.md`의 "푸시 전 추가 스캔" 패턴으로도 함께 검색한다(그 값들은 런북에만 두고 커밋 파일에는 절대 적지 않는다).
3. **`.env.example`은 placeholder만** — 실제 키가 들어가지 않았는지 확인한다.
4. **신규 파일이 비밀 운반체가 아닌지** — 덤프·로그·백업(`*.log`, `docker compose config`/`.env` 출력 등)이 섞이지 않았는지 확인한다.
5. 통과하면 푸시. 위 절차는 생략하지 말고 매 푸시 전에 실행한다.

---

## 지시 우선순위

1. 사용자 요청
2. 이 `AGENTS.md`
3. `SKILL.md`
4. `docs/architecture.md`, `docs/decisions.md`
5. `docs/tasks.md`, `docs/journal.md`, `README.md`
6. 기존 코드와 테스트

---

## 절대 하지 말 것 (DO NOT)

1. **`main` 직접 푸시 금지**: 반드시 feature 브랜치 + PR 제출 방식을 사용한다.
2. **비즈니스 로직과 인프라 관리의 혼선 금지**: 본 서비스는 PostgreSQL, RustFS의 컨테이너/상태 관리만을 목적으로 한다. PinVi의 여행 예약, 기상 통계 등 상위 도메인 비즈니스 코드를 이곳에 섞지 않는다.
3. **'use client' 누락 금지**: 프론트엔드에서 React 훅 또는 DOM 조작을 수행하는 Next.js 컴포넌트에는 첫 줄에 반드시 `'use client'` 지시어를 추가한다.
4. **포트 충돌 유발 금지**: PostgreSQL(`12500`/`12600`/`12700`/`12800` — geo/concierge/map/pinvi 전용 instance, ADR-37; `11000` — 공용 제어 평면 instance, ADR-44/ADR-45/ADR-46. concierge는 ADR-44로 `11000`쪽 role/database로 **이전을 마쳤고**(2026-09-19/20) `12600` instance는 롤백 보관용으로 남는다. geo는 ADR-45로 이전 준비(role/database 생성 코드)까지 끝났고 실제 data cutover는 별도 배포 단계다 — 그때까지 `12500` instance가 계속 활성이다. PinVi는 ADR-46으로 `11000`쪽으로 **이전을 마쳤고**(데이터 보존 없이 fresh 구성) `12800` instance는 롤백 보관용으로 남는다. map은 ADR-53으로 `11000`쪽으로 옮기고 `12700` instance는 멈춘 롤백 사본으로 남는다), RustFS(`12101`, `12105`), Grafana(`12104`), cAdvisor(`12103`), Prometheus(`12102`)(이 셋은 2026-09-21 ADR-48로 `12205`/`12301`/`12401`에서 재배치됐다 — `docs/ports.md` 참고), weather Web(`12205`, 2026-10-08 ADR-57 — 옛 Grafana 자리), `kor-travel-geo`(`12501`, `12505`), `kor-travel-concierge`(`12601`, `12602`, `12605`), `kor-travel-map`(`12701`, `12702`, `12705`), PinVi(`12801`, `12805`), Manager(`12901`, `12905`) 포트는 Kor Travel/PinVi 구성 프로그램이 공용으로 접근할 수 있어야 하므로 임의로 변경하지 않는다.
5. **API 키 및 비밀번호 하드코딩 금지**: `.env` 및 `.env.local` 파일을 사용하고, git에 커밋하지 않는다.
6. **`.codegraph/` 커밋 금지**: 로컬 인덱싱 파일은 개별 에이전트의 로컬 빌드 결과물이므로 git 추적에서 제외한다.
7. **공용 인프라 설정 분산 금지**: PostgreSQL/RustFS의 Docker 생명주기, 포트, credential, bucket 기본값은 이 저장소에서 관리한다. 하위 프로젝트 저장소에 별도 정지/재시작 스크립트를 다시 만들지 않는다.
8. **Docker target 임시 하드코딩 금지**: 새 target, alias, 초기화/복구 step은 `config/docker-targets.yml`에 추가하고 API/CLI/문서가 같은 기준을 읽도록 유지한다.
9. **포트 정책 우회 금지**: 새 로컬 서비스 포트는 `docs/ports.md`의 `12000 + dependency index * 100 + offset` 규칙을 따른다. **PostgreSQL은 프로젝트마다 전용 instance를 쓰고 포트는 각 대역의 `x00`이다(ADR-37)** — 이 규칙 그대로 남은 Manager 프로젝트는 이제 없다(Map도 ADR-53으로 공용 instance로 옮겼다). **concierge(ADR-44, 2026-09-19/20)와 PinVi(ADR-46, 데이터 보존 없이 fresh 구성)는 예외로 `11000` 공용 제어 평면 instance로 이전을 마쳤다. geo도 예외 대상으로 확정됐고(ADR-45) role/database 생성까지 끝났으나, 실제 data cutover는 아직이다** — `11000`은 target별 100단위 대역 밖의 별도 포트이며, 새 프로젝트가 이 instance에 합류해도 이 포트 자체는 바뀌지 않는다. 표준 `5432`를 쓰던 통합 instance는 2026-08-17에 폐지했다.
10. **Windows에서 개발 명령 실행 금지**: `git`, CodeGraph, 패키지 설치, Docker, 서버 실행, 테스트, 빌드, 파일 검색 등 모든 개발/검증 명령을 Windows PowerShell/CMD에서 실행하지 않는다.
11. **Linux 밖에서 git 실행 금지**: 버전 관리 작업은 WSL을 포함한 Linux shell에서만 수행한다.
12. **Playwright E2E 실행 위치 혼선 금지**: Playwright E2E는 우선 n150 Linux 운영 환경에서 실행한다. 불가능할 때만 Windows 호스트 실행을 예외로 허용하고, 예외 사유를 작업 기록에 남긴다.
13. **remote 푸시 전 보안 감사 생략 금지**: `git push`(특히 PR 생성 직전) 전에 위 "remote 푸시 전 보안 감사" 절차를 수행해, 비밀(API 키·세션 시크릿·비밀번호·prod 호스트/도메인 등)이나 `*.local.md`·`.env*`가 스테이징/커밋에 섞이지 않았는지 확인한다. 통과 전에는 푸시하지 않는다.
14. **배포 후 검증 생략 금지**: prod 재배포 후 `/health`·`:12905` 200만 보지 말고, 공개도메인 **브라우저 로그인→대시보드→로그아웃 전환(+WS 재연결 루프 없음)** 까지 확인한다(반복적으로 깨진 항목). 자동 확인은 n150 `scripts/n150-live-e2e.sh`(root 0600 자격 파일, `docs/live-e2e.md`)가 같은 전환과 수집 경보 패널을 읽기 전용으로 본다. 절차·근본원인·복구는 `docs/deploy-runbook.local.md` 참조.
15. **한 사실을 두 곳에 독립 선언 금지**: 같은 사실(revision·digest·포트·역할 목록·workspace 목록·실행 비트 대상 등)을 두 곳 이상에 적어야 한다면 **유도 → 결박 → 탐지** 순으로 내려간다.
    1. **유도**: 사본을 지우고 정본에서 계산한다(glob·import·읽기). 가능하면 여기서 끝낸다.
    2. **결박**: 사본이 *필요한 이유가 있으면*(신뢰 경계 등) 남기되, 두 선언의 **집합 동등성**을 강제하는 테스트를 같은 PR에 넣고 그 테스트 이름을 사본 옆 주석에 적는다.
    3. **탐지**: 위 둘 다 못 하면 그 사실을 `docs/bindings.md`에 등록하고 왜 결박할 수 없는지 적는다.

    그리고 **결박은 그 사실이 깨질 수 있는 가장 이른 지점**에 둔다. 소비 시점(빌드·배포·e2e)이 아니라 선언 시점(회전·커밋·설정)이다. 2026-09-02에 회전 시점에 0초로 판정 가능한 모순이 71분짜리 rebuild를 태운 뒤에야 드러났다.

    도구 수준에서 **애매하면 실패하게** 하는 것이 결박 하나 추가보다 강하다: `npm install` 대신 `npm ci`, 태그 대신 digest 핀, lockfile 없으면 하드 실패.

## 작업 기록과 인계

[작업 기록 규칙](docs/journal-guide.md)에 따라 먼저 `python3 ../kor-travel-common/tools/fragments.py --config docs/fragments.toml print journal`과
`docs/resume.md`를 함께 읽는다. 일반 PR은 `docs/journal.d/<브랜치>.md`에 새 조각을 추가한다.
브랜치의 `/`는 `-`로 바꾸고 후속 작업은 `- 다음:`에 쓴다. `docs/journal.md`는 접기 PR에서만,
`docs/resume.md`는 접기 또는 소유자 우선순위 변경 때만 갱신한다.

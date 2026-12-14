# Kor Travel Docker Manager

자체 작성 코드는 [GNU 일반 공중 사용 허가서 제3판](LICENSE) 또는 수령자가 선택한 이후 판(`GPL-3.0-or-later`)으로 제공합니다. 제7조의 추가 허가는 부여하지 않습니다.
기존 MIT 허가와 외부 구성 요소의 조건은 [저작권 및 허가 고지](THIRD_PARTY_NOTICES.md)에 보존합니다.

PinVi 구동에 필요한 공용 기반 서비스(PostgreSQL / PostGIS, RustFS 등)를 관리하고 실시간으로 모니터링하기 위한 관리 소프트웨어입니다.

`pinvi`, `kor-travel-concierge`, `kor-travel-map`, `kor-travel-geo` 등 포스트그레스와 파일 스토리지를 활용하는 여러 서비스에서 이 인프라를 안정적으로 공용하여 사용할 수 있게 돕습니다.

---

## 기술 스택

- **Backend**: Python 3.11+, FastAPI, Docker SDK for Python, Poetry, pytest, Ruff
- **Frontend**: Next.js 14+ (App Router), TypeScript, TanStack Query (v5), Zod, React Hook Form, Tailwind CSS, Shadcn UI
- **Infrastructure**: Docker / Docker Compose (PostgreSQL / PostGIS, RustFS)

---

## 프로젝트 구조

```
kor-travel-docker-manager/
├── backend/            # Python FastAPI 백엔드 서비스
├── config/             # Docker target alias, 의존 순서, 초기화 step 설정
├── frontend/           # Next.js 프론트엔드 대시보드 웹
├── docs/               # 아키텍처, 결정 사항(ADR), 일지 및 백로그 문서
├── docker-compose.yml  # PostgreSQL, RustFS, geo/conc/map/pinvi 로컬 구동용 compose 설정
├── AGENTS.md           # AI 에이전트 협업 정책 및 언어 규칙
├── SKILL.md            # 에이전트 개발 매뉴얼 및 명령어 세트
└── CLAUDE.md           # 세션 컨텍스트 가이드
```

---

## 시작하기

상세한 개발 환경 셋업 및 가이드는 [개발 환경 셋업 가이드](docs/dev-environment.md) 문서를 참고해 주세요.

### 1. 인프라 컨테이너 구동

백엔드 패키지를 설치한 뒤 정식 CLI를 사용할 수 있습니다.

```bash
cd /mnt/f/dev/kor-travel-docker-manager/backend
poetry install
poetry run ktdctl targets list
poetry run ktdctl srv --build
```

`kor-travel-geo`만 필요한 경우:

```bash
poetry run ktdctl geo --build
```

공식 target은 `storage`, `gra`, `cadv`, `prom`, `geo`, `conc`, `map`, `pinvi`, `weather`, `all`이며, `srv`와 `main`은 `pinvi`, `default`는 `all`을 가리키는 별칭입니다. `config/docker-targets.yml`의 `dependency_order`는 결정적 표시 순서이고, 실제 실행 범위는 각 target의 `depends_on` DAG 전이 폐포를 따른다. 따라서 `conc`는 `geo`에 의존하지 않고, `map`이 `geo`와 `conc` 모두에 의존한다.

기본 접속 정보는 다음과 같습니다.

| 대상 | Host 포트 | 접속 정보 |
|------|-----------|-----------|
| PostgreSQL / PostGIS | `11000` | 공용 `kor-travel-shared-postgres`(concierge·geo·Map·PinVi·weather·transport, ADR-44~47·ADR-53). loopback 전용이고 `5432`는 쓰지 않는다. 옛 전용 instance(`12500`·`12600`·`12800`)는 2026-09-28에, Map 전용(`12700`)은 ADR-53 이전 창에서 뺐다 |
| RustFS S3 API | `12101` | `http://127.0.0.1:12101` |
| RustFS console | `12105` | `http://127.0.0.1:12105/rustfs/console/` |
| Grafana Web UI | `12104`(ADR-48) | `http://127.0.0.1:12104` |
| cAdvisor Exporter | `12103`(ADR-48) | `http://127.0.0.1:12103` |
| Prometheus | `12102`(ADR-48) | `http://127.0.0.1:12102` |
| kor-travel-geo API | `12501` | `http://127.0.0.1:12501` |
| kor-travel-geo Web UI | `12505` | `http://127.0.0.1:12505` |
| kor-travel-concierge API | `12601` | `http://127.0.0.1:12601` |
| kor-travel-concierge MCP | `12602` | `http://127.0.0.1:12602/mcp` |
| kor-travel-concierge Web UI | `12605` | `http://127.0.0.1:12605` |
| kor-travel-map API | `12701` | `http://127.0.0.1:12701` |
| kor-travel-map Dagster | `12702` | `http://127.0.0.1:12702` |
| kor-travel-map Web UI | `12705` | `http://127.0.0.1:12705` |
| PinVi API | `12801` | `http://127.0.0.1:12801` |
| PinVi Web UI | `12805` | `http://127.0.0.1:12805` |
| Manager Backend API | `12901` | `http://127.0.0.1:12901` |
| Manager Dashboard Web | `12905` | `http://127.0.0.1:12905` |

Kor Travel/PinVi 계열 전체 포트 정책과 관련 로컬 레포 조사 결과는 [로컬 포트 정책](docs/ports.md)을 참고해 주세요.

**다른 프로젝트에서 이 플랫폼을 참조한다면** 먼저 [플랫폼 전체 구조](docs/platform-topology.md)를 읽어 주세요 — 소유 경계(내부 target vs 외부 target), 등록되는 자리, 데이터·제어 평면의 현재 배치,
자격증명 배선 규약, 새 프로젝트 합류 절차가 한 장에 있습니다.

정지/재시작은 같은 CLI에서 수행합니다. 컨테이너의 `stop_grace_period`만큼 정상 종료를 기다립니다(공용 PostgreSQL은 300초).

```bash
poetry run ktdctl action kor-travel-geo-api restart
poetry run ktdctl action rustfs stop
```

Docker 관리 설계와 CLI/API 상세는 [Docker 관리 설계](docs/docker-management.md)를 참고해 주세요.

### 2. 백엔드 실행
```bash
cd backend
poetry install
poetry run uvicorn kor_travel_docker_manager.main:app --host 0.0.0.0 --port 12901 --reload
```

### 3. 프론트엔드 실행
```bash
cd frontend
# 저장소 .nvmrc의 Node 26.13.1을 선택한 개발 shell에서 실행
npm install --global "$(node -p 'require("./package.json").packageManager')"
npm ci --engine-strict
npm run dev
```

---

## 에이전트 협업 규칙

본 저장소는 다양한 AI 에이전트들과 협업하여 개발됩니다. 저장소 기여 규칙은 [AGENTS.md](AGENTS.md)를 참고해 주시고, 쉘 커맨드 및 체크리스트는 [SKILL.md](SKILL.md)를 읽어 주시기 바랍니다.


Concierge 공용 Dagster(ADR-55): `conc` 기본 runtime은 `kor-travel-concierge-dagster-code-server`를
사용한다. 공유 제어 평면·기존 child-health/reaper를 재사용한다. old APScheduler의
`legacy-scheduler` rollback profile은 2026-11-02에 compose에서 지웠다. 앱 migration/backend 전환은 Concierge 적용 가이드를 따른다.

프론트엔드의 선택 도구와 C11 실제 수용 경계는 [도구·검증 계약](docs/frontend-toolchain.md)을 따른다.

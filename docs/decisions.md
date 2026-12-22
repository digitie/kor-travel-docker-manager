# DECISIONS — Architecture Decision Records

본 문서는 `kor-travel-docker-manager` 프로젝트의 의사결정을 시간순으로 누적한다. 결정이 뒤집힐 때도 이전 기록은 지우지 않고 `superseded by ADR-XXX`로 표시한다.

## ADR 표준 형식

```text
## ADR-NNN: <결정 요약>

- 상태: proposed | accepted | superseded by ADR-XXX
- 날짜: YYYY-MM-DD
- 결정자: <agent | human>

### 컨텍스트
<무엇이 문제였나. 어떤 제약·요구가 있었나.>

### 결정
<무엇을 정했는가. 한 문장으로.>

### 근거
- 

### 결과(긍정)
- 

### 결과(부정)
- 

### 후속
- (open) 추가 검증 필요한 사항
```

---

## 과거 기록 아카이브

파일이 에이전트 read 한도(256 KB)를 넘어 2026-10-13에 **ADR-1~40**을 [`decisions-archive-01.md`](decisions-archive-01.md)로,
2026-10-20에 **ADR-41~50**(ADR-49는 결번)을 [`decisions-archive-02.md`](decisions-archive-02.md)로 옮겼다(본문은 byte 그대로,
번호·제목·상태 불변 — 역사는 다시 쓰지 않는다). 2026-12-12에 **ADR-51~57**을 [`decisions-archive-03.md`](decisions-archive-03.md)로 옮겼다(같은 방식). 이 파일에는 ADR-58부터 있다. 번호는 계속 이어진다.
아카이브된 ADR을 인용할 때도 번호만 적는다(`ADR-37`처럼) — 어느 파일에 있는지는 아래 표가 말한다.

**분리 완료(2026-10-20).** 2026-10-13 분리 뒤에도 이 파일은 ≈239 KB(ADR-58 포함)로 여유가 ≈22 KB뿐이었다. ADR-41~50(41~48·50 —
ADR-49는 결번)을 파일 순서상 가장 오래된 연속 구간(ADR-41 시작부터 ADR-51 직전까지, 그 사이의 ADR-50이 ADR-48 앞에 있던 순서 그대로)
으로 뽑아 `decisions-archive-02.md`에 byte 그대로 옮기고 이 파일에는 ADR-51부터 남겼다(분리 전후 `## ADR-` 제목 집합 대조 완료). **다음
분리 규칙**: 이 파일이 다시 200 KB를 넘는 상태에서 ADR을 더하는 PR은 가장 오래된 아직-본문에-남은 연속 구간을 같은 방식(byte 그대로,
아래 인덱스 표에 행 추가, 분리 전후 `## ADR-` 제목 집합 대조)으로 `decisions-archive-03.md`에 옮긴다.

| 번호 | 제목 | 상태(이동 당시 첫 줄 — 여러 줄이면 요약) | 파일 |
|---|---|---|---|
| ADR-1 | 모노레포 구조 채택 (FastAPI 백엔드 + Next.js 프론트엔드) | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-1-모노레포-구조-채택-fastapi-백엔드--nextjs-프론트엔드) |
| ADR-2 | Docker 데몬 제어를 위해 Python Docker SDK 채택 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-2-docker-데몬-제어를-위해-python-docker-sdk-채택) |
| ADR-3 | 프론트엔드 상태 관리에 TanStack Query 채택 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-3-프론트엔드-상태-관리에-tanstack-query-채택) |
| ADR-4 | 에이전트 친화적 문서 및 설정 구조 채택 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-4-에이전트-친화적-문서-및-설정-구조-채택) |
| ADR-5 | Kor Travel/PinVi 계열 PostgreSQL 생명주기를 통합 DB 컨테이너로 관리한다 | superseded (ADR-37, 2026-08-17; Docker 생명주기 일원화 원칙은 유지) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-5-kor-travelpinvi-계열-postgresql-생명주기를-통합-db-컨테이너로-관리한다) |
| ADR-6 | BMW M 시각 양식의 인프라 대시보드 수렴 및 react-doctor 최적화 | superseded (ADR-36, 2026-08-13; React 구조 개선 기록은 유지) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-6-bmw-m-시각-양식의-인프라-대시보드-수렴-및-react-doctor-최적화) |
| ADR-7 | Kor Travel/PinVi 전용 Docker Manager 및 Python CLI 채택 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-7-kor-travelpinvi-전용-docker-manager-및-python-cli-채택) |
| ADR-8 | 짧은 CLI 별칭과 설정 파일 기반 의존 순서를 채택한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-8-짧은-cli-별칭과-설정-파일-기반-의존-순서를-채택한다) |
| ADR-9 | Kor Travel/PinVi 계열 로컬 포트 대역 정책을 일원화한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-9-kor-travelpinvi-계열-로컬-포트-대역-정책을-일원화한다) |
| ADR-10 | Prometheus, Grafana, Exporter 관측 스택을 별도 컨테이너로 분리한다 | accepted (host 포트 배정만 ADR-48로 2026-09-21 superseded — 본문 참조) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-10-prometheus-grafana-exporter-관측-스택을-별도-컨테이너로-분리한다) |
| ADR-11 | Kor Travel Geo와 Kor Travel Concierge 공식명을 채택하고 과거 이름 수용 계층을 제거한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-11-kor-travel-geo와-kor-travel-concierge-공식명을-채택하고-과거-이름-수용-계층을-제거한다) |
| ADR-12 | 프로젝트명을 Kor Travel Docker Manager로 변경하고 CLI를 `ktdctl`로 전환한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-12-프로젝트명을-kor-travel-docker-manager로-변경하고-cli를-ktdctl로-전환한다) |
| ADR-13 | Kor Travel Geo DB명, 컨테이너명, 데이터 경로를 현재 앱 기준으로 맞춘다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-13-kor-travel-geo-db명-컨테이너명-데이터-경로를-현재-앱-기준으로-맞춘다) |
| ADR-14 | 앱 target 흐름을 `geo -> conc -> map -> pinvi`로 재정렬하고 실제 앱 컨테이너를 manager에서 빌드한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-14-앱-target-흐름을-geo---conc---map---pinvi로-재정렬하고-실제-앱-컨테이너를-manager에서-빌드한다) |
| ADR-15 | 운영(prod) 공개 주소를 gitignore된 `.env`/`.env.production`로 주입하고 CORS Origin을 환경변수화한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-15-운영prod-공개-주소를-gitignore된-envenvproduction로-주입하고-cors-origin을-환경변수화한다) |
| ADR-16 | dev 기본 네트워크를 Docker host 모드로 전환하고 컨테이너=호스트 포트로 통일한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-16-dev-기본-네트워크를-docker-host-모드로-전환하고-컨테이너호스트-포트로-통일한다) |
| ADR-17 | 프론트엔드를 Tailwind v4 + StyleSeed 라이트 토큰으로 전환하고 전역 오류 복구 boundary를 추가한다 | superseded (ADR-36, 2026-08-13; Tailwind v4·오류 복구 boundary 기록은 유지) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-17-프론트엔드를-tailwind-v4--styleseed-라이트-토큰으로-전환하고-전역-오류-복구-boundary를-추가한다) |
| ADR-18 | target 의존을 선형 누적에서 `depends_on` DAG로 전환한다 (concierge는 geo 비의존) | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-18-target-의존을-선형-누적에서-depends_on-dag로-전환한다-concierge는-geo-비의존) |
| ADR-19 | 관리자 인증과 공개 API 키 관리를 `kor-travel-geo` PR #399 패턴으로 맞춘다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-19-관리자-인증과-공개-api-키-관리를-kor-travel-geo-pr-399-패턴으로-맞춘다) |
| ADR-20 | Map↔PinVi ops principal을 API 전용 read/cancel capability로 배포한다 | accepted (ops principal) / compatible-pair 실행 부분 superseded (application `300`) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-20-mappinvi-ops-principal을-api-전용-readcancel-capability로-배포한다) |
| ADR-21 | C6c compatible pair에 clean source revision을 결박한다 | partially superseded (application `300` v6/v8 authority) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-21-c6c-compatible-pair에-clean-source-revision을-결박한다) |
| ADR-22 | cAdvisor listen·healthcheck 포트를 단일 정본으로 관리한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-22-cadvisor-listenhealthcheck-포트를-단일-정본으로-관리한다) |
| ADR-23 | Map production API 인증 환경을 C6c runtime set에 결박한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-23-map-production-api-인증-환경을-c6c-runtime-set에-결박한다) |
| ADR-24 | Map destructive enablement는 Manager production source가 명시 승인한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-24-map-destructive-enablement는-manager-production-source가-명시-승인한다) |
| ADR-25 | Map feature 관리 REST는 Manager production source가 명시 활성화한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-25-map-feature-관리-rest는-manager-production-source가-명시-활성화한다) |
| ADR-26 | compatible-pair image를 content-addressed local reference로 보존한다 | partially superseded (application `300` v6/v8 authority) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-26-compatible-pair-image를-content-addressed-local-reference로-보존한다) |
| ADR-27 | compatible-pair readiness는 canonical resolved Compose의 healthcheck 선언을 따른다 | partially superseded (application `300` v6/v8 authority) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-27-compatible-pair-readiness는-canonical-resolved-compose의-healthcheck-선언을-따른다) |
| ADR-28 | cache-target 최초 production 전환은 default-off runner와 durable receipt로 수행한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-28-cache-target-최초-production-전환은-default-off-runner와-durable-receipt로-수행한다) |
| ADR-29 | cache-target의 긴 pre-forward 검증은 독립 사전 진단 gate로 분리한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-29-cache-target의-긴-pre-forward-검증은-독립-사전-진단-gate로-분리한다) |
| ADR-30 | legacy pre-stop diagnostic은 제한된 Manager receipt로만 퇴역한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-30-legacy-pre-stop-diagnostic은-제한된-manager-receipt로만-퇴역한다) |
| ADR-31 | pinned compatible-pair drift는 one-shot bootstrap transaction으로만 수렴한다 | superseded (ADR-34, 2026-08-06) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-31-pinned-compatible-pair-drift는-one-shot-bootstrap-transaction으로만-수렴한다) |
| ADR-32 | pinned source selection은 user-owned Git checkout과 분리한 trusted transaction이다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-32-pinned-source-selection은-user-owned-git-checkout과-분리한-trusted-transaction이다) |
| ADR-33 | release pin 교체는 source와 runtime contract input을 같은 generation으로 설치한다 | partially superseded (F1D runtime/recovery와 legacy state 부분은 ADR-34, 2026-08-06) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-33-release-pin-교체는-source와-runtime-contract-input을-같은-generation으로-설치한다) |
| ADR-34 | 비운영 deployment는 완전한 runtime generation과 새 schema로 재구축한다 | partially superseded (application-300 candidate·manifest/journal은 ADR-39, 2026-08-25) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-34-비운영-deployment는-완전한-runtime-generation과-새-schema로-재구축한다) |
| ADR-35 | Map ADR-090 principal은 전용 PostgreSQL instance에서만 bootstrap한다 | superseded (ADR-37, 2026-08-17; Map principal 경계 원칙은 ADR-53이 다시 supersede — 본문 참조) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-35-map-adr-090-principal은-전용-postgresql-instance에서만-bootstrap한다) |
| ADR-36 | 운영 콘솔을 Cobalt Workbench 디자인 시스템으로 수렴한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-36-운영-콘솔을-cobalt-workbench-디자인-시스템으로-수렴한다) |
| ADR-37 | PostgreSQL은 프로젝트마다 전용 instance를 쓰고 DB 포트는 대역의 `x00`이다 | accepted (concierge 범위는 ADR-44로 일부 superseded; 이후 ADR-45/46/47/53이 나머지 범위도 — 본문 참조) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-37-postgresql은-프로젝트마다-전용-instance를-쓰고-db-포트는-대역의-x00이다) |
| ADR-38 | `pinvi-pair capture`는 컨테이너를 관측만 하고 C7 runner용 v4 manifest를 원자적으로 갱신한다 | superseded (2026-08-26, application `300` v6/v8 단일 정본) | [`decisions-archive-01.md`](decisions-archive-01.md#adr-38-pinvi-pair-capture는-컨테이너를-관측만-하고-c7-runner용-v4-manifest를-원자적으로-갱신한다) |
| ADR-39 | Map application은 paired candidate와 fresh `300` 증거로만 재구축한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-39-map-application은-paired-candidate와-fresh-300-증거로만-재구축한다) |
| ADR-40 | pinned revision은 코드 상수가 아니라 root 소유 registry 파일이 소유하고, pinset의 생애 상태를 기계가 강제한다 | accepted | [`decisions-archive-01.md`](decisions-archive-01.md#adr-40-pinned-revision은-코드-상수가-아니라-root-소유-registry-파일이-소유하고-pinset의-생애-상태를-기계가-강제한다) |
| ADR-41 | host mutation lease는 부팅 시점에 만들고, 상호배제는 자기 자신이 보증한다 | accepted (두 번째 lease `pinned-runtime-rebuild.lock`과 비운영 lock 경로의 process env — 본문 참조) | [`decisions-archive-02.md`](decisions-archive-02.md#adr-41-host-mutation-lease는-부팅-시점에-만들고-상호배제는-자기-자신이-보증한다) |
| ADR-42 | Map application head는 candidate가 선언하고 두 독립 출처가 합의할 때만 받는다 | accepted | [`decisions-archive-02.md`](decisions-archive-02.md#adr-42-map-application-head는-candidate가-선언하고-두-독립-출처가-합의할-때만-받는다) |
| ADR-43 | 봉인된 baseline digest는 `300` 도달 순간에만 대조하고, 그 너머는 receipt가 정본이다 | accepted | [`decisions-archive-02.md`](decisions-archive-02.md#adr-43-봉인된-baseline-digest는-300-도달-순간에만-대조하고-그-너머는-receipt가-정본이다) |
| ADR-44 | concierge를 공용 제어 평면 PostgreSQL instance(`:11000`)로 이전한다 — ADR-37의 concierge 범위 부분 supersede | accepted (구현 진행 중 — instance·role·database는 이 변경으로 만들어졌고, 본문 참조) | [`decisions-archive-02.md`](decisions-archive-02.md#adr-44-concierge를-공용-제어-평면-postgresql-instance11000로-이전한다--adr-37의-concierge-범위-부분-supersede) |
| ADR-45 | geo를 공용 제어 평면 PostgreSQL instance(`:11000`)로 이전한다 — ADR-37의 geo 범위 부분 supersede | accepted (구현 진행 중 — instance·role·database 생성 코드는 이 변경으로, 본문 참조) | [`decisions-archive-02.md`](decisions-archive-02.md#adr-45-geo를-공용-제어-평면-postgresql-instance11000로-이전한다--adr-37의-geo-범위-부분-supersede) |
| ADR-46 | PinVi를 공용 제어 평면 PostgreSQL instance(`:11000`)로 이전한다 — 데이터 보존 없이, ADR-44의 pinvi 범위 확장 | accepted (구현 진행 중 — instance·role·database·DSN 배선은 이 변경으로, 본문 참조) | [`decisions-archive-02.md`](decisions-archive-02.md#adr-46-pinvi를-공용-제어-평면-postgresql-instance11000로-이전한다--데이터-보존-없이-adr-44의-pinvi-범위-확장) |
| ADR-47 | weather를 external target에서 Manager internal target으로 전환한다 — 앱·Dagster DB 둘 다 공용 instance로, 데이터 보존 없이 | accepted (Web 포트 `14105` 부분만 2026-10-08 ADR-57로 superseded — `12205`. 본문 참조) | [`decisions-archive-02.md`](decisions-archive-02.md#adr-47-weather를-external-target에서-manager-internal-target으로-전환한다--앱dagster-db-둘-다-공용-instance로-데이터-보존-없이) |
| ADR-48 | Prometheus/cAdvisor/Grafana host 포트를 12102/12103/12104로 재배정한다 — ADR-10의 포트 배정 부분 supersede | accepted (repo-level 설정·문서 변경만 이 변경의 범위 — n150 실제 재배포는 별도, 본문 참조) | [`decisions-archive-02.md`](decisions-archive-02.md#adr-48-prometheuscadvisorgrafana-host-포트를-121021210312104로-재배정한다--adr-10의-포트-배정-부분-supersede) |
| ADR-50 | 보안모델과 이미지 정합성은 과결박 없이 단순하게 간다 — 상시 설계 원칙 | accepted (상시 원칙 — 개별 변경이 아니라 앞으로의 모든 설계 결정에 적용) | [`decisions-archive-02.md`](decisions-archive-02.md#adr-50-보안모델과-이미지-정합성은-과결박-없이-단순하게-간다--상시-설계-원칙) |
| ADR-51 | 배포는 마이그레이션 전진이다 — 자동 리셋을 없애고, 재구축 상태기계와 봉인·신뢰 릴리스 결박을 걷어낸다 | accepted | [`decisions-archive-03.md`](decisions-archive-03.md#adr-51-배포는-마이그레이션-전진이다--자동-리셋을-없애고-재구축-상태기계와-봉인신뢰-릴리스-결박을-걷어낸다) |
| ADR-52 | 공용 PostgreSQL instance는 PID 1에 init을 두고, healthcheck는 exec 형식으로 binary를 직접 부른다 | accepted | [`decisions-archive-03.md`](decisions-archive-03.md#adr-52-공용-postgresql-instance는-pid-1에-init을-두고-healthcheck는-exec-형식으로-binary를-직접-부른다) |
| ADR-53 | Map의 두 DB를 공용 instance로 옮긴다 — ADR-35의 Map principal 경계를 이 topology에서 supersede | accepted — 효력은 PR마다 다르다. 결정 4(튜닝·백업 예약분)는 MT와 | [`decisions-archive-03.md`](decisions-archive-03.md#adr-53-map의-두-db를-공용-instance로-옮긴다--adr-35의-map-principal-경계를-이-topology에서-supersede) |
| ADR-54 | 공용 Dagster 제어 평면 3단계 — 공용 daemon·webserver·gateway와 target별 합류 스위치 | accepted — 효력은 정의까지다. 모든 target이 `own`이라 plane은 빈 workspace로 돌고 어느 프로젝트도 | [`decisions-archive-03.md`](decisions-archive-03.md#adr-54-공용-dagster-제어-평면-3단계--공용-daemonwebservergateway와-target별-합류-스위치) |
| ADR-55 | Concierge는 공용 Dagster code server로 합류한다 | accepted | [`decisions-archive-03.md`](decisions-archive-03.md#adr-55-concierge는-공용-dagster-code-server로-합류한다) |
| ADR-56 | C6c `env_file` 누출은 그 파일의 loader 모두가 원본에서 받지 않는 값이다 | accepted | [`decisions-archive-03.md`](decisions-archive-03.md#adr-56-c6c-env_file-누출은-그-파일의-loader-모두가-원본에서-받지-않는-값이다) |
| ADR-57 | weather Web은 host 포트 `12205`에서 듣는다 — 141xx 대역 밖의 의도된 예외 | accepted (repo-level 설정·문서 변경만 이 변경의 범위 — n150 재배포는 별도 단계) | [`decisions-archive-03.md`](decisions-archive-03.md#adr-57-weather-web은-host-포트-12205에서-듣는다--141xx-대역-밖의-의도된-예외) |

---

## ADR-58: 두 번째 Docker 호스트(odroid `192.168.1.13`) — 호스트 프로필 Manager와 호스트당 Dagster plane·PostgreSQL

- 상태: **accepted**(2026-10-20 — T-MGR-01a~05(01a·01a-F·01b·01c·02·02r·03·03r·04·04r·05)가 전부 설치됐다: registry
  호스트 차원·R1~R5·R7, workspace/consumer-origin/Prometheus/PG 수치·이미지 env 파생물, `ensure` 프리플라이트 효과
  검사가 머지돼 n150에 반영됐다(`docs/tasks-done.md` 해당 항목). **아직 계획인 부분(T-MGR-06 — host 플립 PR ×3: transport
  → weather → geo)**: odroid로의 실제 이전은 미집행이며, 그 세 target의 "odroid에서 실행 중" 서술은 여전히 계획이다 —
  아래 "결정"·"관련 문서" 중 파생 **구조**(registry 호스트 차원, 각 파생기, 프리플라이트)는 현황이고, odroid가 **실제로
  맡는 호스트**라는 서술만 계획으로 남는다. 2026-10-13~16 "잠정 시행"으로 선반영된 부분은 T-MGR-NH(일반화, 완료)로
  대체됐다 — 아래 본문은 설계 당시 기록이며 일반화 이후 실제 구조는 `docs/multi-host.md`가 정본이다)
- 날짜: 2026-10-13
- 결정자: 사용자(소유자 — "geo·weather·transport를 odroid로", "포트·URL·이름은 n150과 동일하고 호스트만 `.14 → .13`",
  "데이터 보존·롤백은 검토하지 않는다(다시 로드)", "Manager는 범용성을 유지한다 — 리터럴 결박 대신 rendered 모델
  파생·런타임 검증·규칙 고정", "설계와 각 프로젝트 문서 수정해서 코딩을 할 수 있게 준비하고 각각 PR 머지까지 진행"),
  Claude
- 관련: ADR-47(weather internal target — loopback 전제), ADR-50(과결박 없이), ADR-51(installer에 로직을 더하지 않는다),
  ADR-52(PG `init`·exec probe), ADR-53(Map 두 DB의 공용 instance 이전 — 공용 PG 튜닝 수치는 compose `command:` 리터럴
  `docker-compose.yml:254-279`), ADR-54(공용 Dagster plane — "plane 하나"), ADR-57(weather Web
  `12205`), `docs/platform-topology.md` §10, `docs/ports.md` "호스트 규칙", `docs/prod-deployment.md` §9,
  `docs/docker-management.md` §3.2, `docs/shared-postgres-onboarding.md` §11, `docs/bindings.md` B-5~B-9.
  교차 저장소(같은 날, 같은 설계에서): transport ADR-014, geo ADR-070, Map ADR-110, concierge ADR-50, weather
  `docs/decisions.md` 인덱스(Map 번호 거울), PinVi는 그 저장소 규약의 다음 번호. Track 1(geo 주소 갱신 대응: geo ADR-069·
  Map ADR-109·concierge ADR-49·transport T-045)은 이미 main에 머지돼 있다 — 상호작용은 "관계" 절.
- 설계 정본: Track 2 설계 최종본(2026-10-13, 저장소 밖 — 절 1~15, 변경 결정 목록, 리뷰 반영 기록 3차, 실측 반영 기록)과
  그 fact base. 이 ADR은 그 설계의 **결정**만 옮기고 수치·근거는 요약한다. 인용 `file:line`은 이 저장소 `094d397`
  (origin/main, 2026-10-13) 기준이다. 설계 최종본의 절 번호를 인용할 때는 항상 "설계 §x.y"로 접두한다 — 접두 없는 `§`는 이
  저장소 문서의 절이다.

### 컨텍스트

**바꿔야 할 단일 호스트 전제(S1~S19; S9는 transport 저장소 몫).** Manager는 호스트가 하나라는 가정을 코드·registry·compose·테스트
네 층에 두고 있다.

| # | 전제 | 근거(`094d397`) |
|---|---|---|
| S1 | Docker 클라이언트는 로컬 소켓(`docker.from_env()`); compose는 로컬 `working_dir`에서 subprocess | `backend/src/kor_travel_docker_manager/services/docker_service.py:717-722`; `services/compose_service.py:3137-3166` |
| S2 | 전부 `network_mode: host`, 서비스 간 참조 `127.0.0.1:<port>` | `.env.example:5`; `docs/ports.md` "기본 규칙" |
| S3 | registry target에 **host 필드가 없다**; `connection:`은 URL과 설명 문자열이 섞여 있다; 한 컨테이너가 여러 target에 속한다(service 이름 `kor-travel-shared-postgres`는 geo·conc·map·pinvi·weather·dagster **6개** target의 `services:`에 있고, containers 키는 `kor-travel-shared-postgresql`이다 — 결정 1의 host 합집합은 **service 이름**으로 센다) | `config/docker-targets.yml:23-345`(containers; `:24-26` 이름 쌍), `:438,492,531,590,731,798`(services), `:778-800`(dagster target) |
| S4 | 외부 target `working_dir`는 로더가 **절대 경로·정규화만** 검증한다; 로컬 존재 대조는 `ktdctl targets validate --check-coordinates` **옵트인**(기본 off)뿐이다 | `services/registry.py:942-972`; `cli.py:183,1722` |
| S5 | C6c: PG는 정확히 하나, `listen_addresses=127.0.0.1`, DSN host `127.0.0.1` | `services/c6c_deployment.py:974-990,1392-1394` |
| S6 | 호스트 bind는 n150 절대 경로, build context는 `../kor-travel-{geo,weather}` | `config/docker-targets.yml:868-`(compose_binds); `docker-compose.yml:1083,2403`(geo api·cs)·`:2705`(weather) |
| S7 | 공용 workspace는 host `127.0.0.1`로만 파생(0.0.0.0은 127.0.0.1로 정규화); 테스트·cutover가 강제 | `services/runtime_topology.py:247-255`; `backend/tests/test_dagster_shared_workspace_is_derived.py:420,503-505`; `scripts/dagster-shared-cutover.sh:202-203` |
| S8 | 유일한 원격 추상은 `offbox-sync`(SSH/rsync **push**, 백업 전송만) | `services/offbox_backup_sync.py:1-16,40-45` |
| S9 | (transport 저장소 몫 — transport ADR-014) 배포 스크립트가 `.14` 외 호스트를 거부하고 DSN `@127.0.0.1:11000`을 `require_exact` | transport `scripts/deploy-server14.sh`·`deploy-server14-remote.sh`; Manager는 R2/R4 효과(`targets validate --json`)만 제공 |
| S10 | compose subprocess에는 allowlist + `DOCKER_*`만 통과한다; compose 파일은 root `.env`와 프로세스 env만 읽고 **registry를 읽지 못한다** | `services/compose_service.py:3154-3158` |
| S11 | Manager backend는 compose 서비스가 아니라 **systemd**(`ktdm-backend`, uvicorn `0.0.0.0:12901`); 설치는 root clone + 오프라인 wheelhouse + trusted installer | `deploy/systemd/ktdm-backend.service:29`; `scripts/install-ktdm-trusted-release:28`; `docs/prod-deployment.md` §3·§3.1 |
| S12 | 공용 plane의 `dagster.yaml`·`workspace.yaml` digest가 **compose 리터럴**이고 healthcheck가 마운트 파일 sha256[:16]과 대조해 다르면 exit. instance digest 리터럴 **7곳**(daemon·webserver·conc/map/pinvi/geo/weather 코드서버), workspace digest 2곳 | `docker-compose.yml:828-829,847,898-899,911,1373,1713,2128,2442,2838` |
| S13 | 공용 PG 서버 이미지는 digest 핀, db-init one-shot 6개는 태그 `postgis/postgis:16-3.5` | `docker-compose.yml:213`; `backend/tests/test_transport_shared_bootstrap_contract.py:23` |
| S14 | 백업 role 목록에 weather가 없다 | `services/standalone_backup.py:57-64` |
| S15 | transport code-server는 Manager 설치 경로의 `dagster.yaml`을 bind한다(transport `docker-compose.shared.yml`) | transport 저장소 |
| S16 | compose `depends_on`이 **tenant 경계를 넘는다**: `kor-travel-map-api → kor-travel-geo-api`(service_healthy). `ensure`는 `--no-deps` 없이 의존 closure를 범위로 센다(C6c 재구축만 `--no-deps` 강제) | `docker-compose.yml:1530-1538`(geo `:1535`, concierge `:1537`), `:1630,1698,1962`(같은 호스트 안 간선); `services/compose_service.py:3572-3589,3714-3719,3935` |
| S17 | Manager compose는 weather base URL을 **PinVi ETL code-server에만** 리터럴로 준다; `pinvi-api` 블록에는 없어 pinvi-api는 코드 기본값 `localhost:14101`로 trip 날씨·weather card를 부른다 | `docker-compose.yml:2142`(ETL 리터럴 `http://127.0.0.1:14101`), `:1943-2018`(pinvi-api 블록 — weather env 없음) |
| S18 | 공용 instance `run_monitoring.max_runtime_seconds: 21600`; 테넌트는 `dagster/max_runtime` 태그로 올린다 | `config/dagster-shared/dagster.yaml:137-144` |
| S19 | weather code-server만 `mem_limit 4g`·`mem_swappiness 10`·`oom_score_adj -500`; 공용 PG·geo code-server에는 `mem_limit`·`oom_score_adj`가 없다; compose 전체에 `memswap_limit` 0건 | `docker-compose.yml:2882-2885,2988,3074`; `:254-269`(PG) |

**소유자 지시와 비범위.** geo·weather·transport 세 서비스와 **그들의 PostgreSQL**을 odroid(`192.168.1.13`)에서 돌리고,
n150(`192.168.1.14`)의 Map/PinVi/concierge/HAProxy는 REST로만 부른다. 포트·URL·컨테이너명·compose 프로젝트명·디렉터리
규칙은 n150과 동일, 호스트만 `.14 → .13`. 데이터 보존·롤백은 비범위 — 세 DB는 **소스에서 재적재**하고 n150의 세 DB는 전환
확인 뒤 drop한다. 레지스트리 도입 없음, replication/HA 없음, Map/PinVi/concierge 재배치 없음. **이중 수집은 금지**한다(두
호스트가 같은 data.go.kr/KRIC/Opinet 키로 동시에 수집하면 오퍼레이션별 일일 한도를 2배 소모) — 전환 중 수집 공백을 받아들인다.

**odroid 실측(2026-10-13, 비root 읽기 전용 프로브 + 소유자 처리 결과).** aarch64 Cortex-A55 ×4 1.8 GHz, RAM 7,676 MiB,
**swap 0**, eMMC 58 GB(`/` + `/var/lib/docker`, 33 G free), NVMe 938 GB ext4 통째 `/mnt/media`(Plex 라이브러리 336 G, 555 G
free, 슬롯 링크 PCIe 2.0 ×1), noble userland + **PID1 systemd 245(focal)** + kernel 5.10.198, **cgroup v1(hybrid) memory
컨트롤러·swap accounting on**, Docker 29.1.3(docker.io), **`docker compose` v2 플러그인·buildx 없음**(python docker-compose 1.29.2만),
IP **DHCP**(NM 프로필 소유 = 보존 서비스 `webvnc-router-network.service`), 호스트 방화벽 없음(Docker iptables 규칙만), 상주
서비스 Plex(32400/32469)·Samba(139/445, `[homes]` 쓰기 가능)·webvnc-router(2121/6080)·8080·1994 + legacy parking-radar
(3000/8000/18000, uvicorn RSS 1.43 GiB)·Portainer(9443). **같은 날 03:4xZ 소유자 처리 완료**: WSL에서 `ssh digitie@192.168.1.13`
직접 접속 가능(종전 "No route"는 WSL Docker 잔재 네트워크가 `.13`을 가린 것 — 제거됨), `/etc/sudoers.d/digitie` NOPASSWD:ALL
(`sudo -n` 동작), `digitie`를 docker 그룹에 추가, `timedatectl set-ntp true` + timesyncd 재시작으로 시계 2026-10-13 03:38Z 동기·RTC
갱신(상주 서비스 유지). **미완**: timesyncd 부팅 순서 사이클 영속화(drop-in — 재부팅 뒤 재발 가능), compose v2·buildx 설치,
방화벽, fstab bind, swapfile. 실측·미완 목록의 정본은 `docs/platform-topology.md` §10.

**하드웨어 판단(요약; 배율은 가정).** A55 코어당 N150의 1/3~1/4(가정) → geo `mv_refresh` 1.2~1.6 h가 4~5 h(6 h 상한의
70~85 %), full load 12 h+. 메모리 예산 7.5 GiB에서 OS·Docker 1.0 + 보존 서비스 0.55(실측 유휴 ≈0.3) 선공제 → 상시 anon ≈5.55,
최악 동시 창(geo run ‖ weather 적재 ‖ Opinet) ≈7.85 → **RAM을 넘는다**(여유 −0.35) — 그래서 memswap 정책·swapfile·geo 플립
조건이 결정에 들어간다. IO는 geo(temp spill·MV swap·GIN·dump)가 수혜, weather는 hot set(≈20 GB 가정)이 캐시 밖이라 IO 의존이
생긴다. n150은 디스크 183 GB·메모리 피크(PG 몫 + geo 4.8 + weather 1.7 + transport 1.4 GiB)·CPU를 돌려받는다.

### 결정

1. **registry에 호스트 차원을 둔다 — `hosts:` 절 + target `host:`.** 주소의 유일한 자리는 `config/docker-targets.yml`의 새
   최상위 절 `hosts:`다(`n150: {addr: 192.168.1.14, default: true}`, `odroid: {addr: 192.168.1.13}`). tenant target(geo·weather·
   transport·map·pinvi·conc)은 `host:` 하나(생략 = default), infra target(storage·dagster·cadv)은 `host: all`(모든 호스트에
   host-local로 존재), prom·gra는 생략(= n150, 관측 결정 11). **컨테이너는 host-local**이다: 같은 이름의 컨테이너는 그것을
   service로 갖는 target들의 host **합집합**에 존재한다(`kor-travel-shared-postgresql`은 `dagster`(all) 때문에 두 호스트 모두;
   `kor-travel-geo-api`는 geo target의 host 하나). 로더 검증: `default: true` 정확히 1개(0·2개는 `TargetsConfigError`), `addr`는
   IPv4 리터럴, `host:` 값은 `hosts` 키 또는 `all`(unknown host 거부), 운영 모드의 `KTDM_HOST` 값은 `hosts` 키. `all` target의
   `include`는 `KTDM_HOST`로 필터해 "이 호스트의 target만"으로 파생한다. **첫 구현(T-MGR-01)은 기제만 넣고 tenant target은
   전부 default host에 둔다.** **n150 렌더(`docker compose config`) 허용 diff 목록 — 단일 정본**(결과(긍정)·후속·`prod-deployment.md`
   §9.2-1 게이트·T-MGR-01c/02/03 수용 기준은 전부 이 목록을 가리킨다; 어느 PR이 목록 밖 줄을 바꾸면 그 PR이 이 목록을 먼저 고친다):
   ① `depends_on` 간선 −1(`kor-travel-map-api → kor-travel-geo-api`, T-MGR-01b) ② geo api/cs 소스 bind +1줄씩(T-MGR-01d)
   ③ pinvi-api 블록 weather env +1줄(T-MGR-01c; 나머지 R2 기본값은 값 불변) ④ workspace bind source 2줄(`workspace.yaml` →
   `workspace.n150.yaml`, `:832,902`; T-MGR-02) ⑤ instance digest 값 7곳 1회(T-MGR-02) ⑥ `oom_score_adj` 줄(PG·plane daemon/webserver)과
   `mem_limit` 있는 서비스마다 `memswap_limit` 줄(T-MGR-03) ⑦ 결정 8 ⅰ 중 n150 compose에 없는 PG `-c` 키 6개(`max_parallel_workers`·
   `_per_gather`·`effective_io_concurrency`·`checkpoint_timeout`·`wal_compression`·`autovacuum_max_workers`)의 env 파생 줄 — 기본값 = PG 16
   서버 기본값이라 효과 0, 테스트가 기본값 == 서버 기본값을 단언(T-MGR-03) ⑧ db-init-geo의 확장 4종 `CREATE … IF NOT EXISTS` 줄
   (결정 3; n150에서는 no-op, T-MGR-03) ⑨ `mem_limit`의 "없음" 기본값 표현(T-MGR-03이 정하면 추가). 값이 바뀌는 것은 ①②③④⑤⑥⑦⑧뿐이고
   PG·geo cs에 n150에서 실효 `mem_limit`는 생기지 않는다.
2. **호스트마다 같은 Manager 인스턴스(호스트 프로필 Manager).** 대안 (1) "n150 Manager 하나가 `DOCKER_HOST=ssh://`로 원격
   Docker"는 체크아웃·`config/`·secrets를 odroid에도 같은 경로로 미러해야 하고(결국 체크아웃 둘), 긴 배포가 ssh 끊김에
   취약하며, C6c "PG 하나" 잠금을 전면 수정한다 → 기각. 대안 (3) "(2) + n150 Manager가 odroid Manager REST 집계"는 기제 하나를
   더 얹는다 → 지금은 두지 않는다(원격 상태는 아래 R4의 HTTP probe로 충분). **Manager 간 SSH는 없다.** 각 Manager는 자기
   로컬 소켓(S1 불변)·자기 호스트 좌표(S6 불변)·자기 wheelhouse(S11)로 돈다. 자기 식별은 root `.env`의 **`KTDM_HOST=<hosts 키>`**
   하나다.
3. **호스트당 Dagster plane + 호스트당 PostgreSQL.** ADR-54의 "공용 plane 하나"와 ADR-47/C6c의 "PG 하나·loopback"은 **호스트
   단위로 범위를 명시**한다(supersede가 아니다 — 한 호스트 안에서는 그대로 참이다). odroid에는 같은 compose의 `dagster`
   target(daemon·webserver `127.0.0.1:11002`·gateway 11001·`dagster_shared`)과 같은 서비스명·포트·bind의 PG
   (`kor-travel-shared-postgres`, 11000, `listen_addresses=127.0.0.1`)가 뜬다. PG는 registry에서 `dagster` target의 service이므로
   **odroid `ensure dagster`가 PG를 올린다**. DB·롤은 n150과 같은 이름(`kor_travel_geo`·`kor_travel_weather`·`kor_travel_transport`·
   `dagster_shared`). **connlimit은 `dagster_shared` 45만**(compose 리터럴 `docker-compose.yml:726,728`); 앱 role 셋은 db-init이
   `CONNECTION LIMIT`을 두지 않아 무제한이고 n150 실측도 같다(fact base — 설계 §5.4의 "15/10/10"은 compose·실측 어디에도 없는 값이라
   쓰지 않는다; odroid도 db-init 그대로). **`kor_travel_transport_dagster`는 만들지 않는다**(Manager db-init-transport는 그것을
   만들지 않으며 — `backend/tests/test_transport_shared_bootstrap_contract.py:35-37,47` — transport backend 코드도 읽지 않는다;
   transport env의 `DAGSTER_POSTGRES_URL`은 그 저장소 compose의 `:?` 보간 때문에 **모양만** 남긴다). pg_hba는 loopback scram만
   (n150의 `10.88.0.0/24` 잔재는 복제하지 않는다). **geo 확장 4종의 생성 주체**: 오늘 db-init-geo는 확장을 만들지 않는다
   (`docker-compose.yml:382-391` 주석 — cutover `pg_restore`가 dump의 `x_extension` 배치를 재생하게 두려고; one-shot이 만드는 확장은
   concierge postgis 1종 `:371`뿐, onboarding §4.3). odroid는 pg_restore 없는 fresh 경로이고 app role은 NOSUPERUSER라 postgis를
   만들 수 없으므로 **T-MGR-03이 db-init-geo에 `CREATE SCHEMA IF NOT EXISTS x_extension` + `CREATE EXTENSION IF NOT EXISTS {postgis,
   pg_trgm,unaccent,pg_stat_statements} SCHEMA x_extension`을 더한다**(geo DDL과 같은 배치 — compose 주석 `:384-387`; 스키마 소유는
   geo ADR-070과 맞춘다; n150에서는 전부 존재해 no-op). weather·transport는 n150에서도 fresh DB로 합류했고 소스에 `CREATE EXTENSION`이
   없어 공백이 없다. **transport role/DB one-shot의 실행 경로**: `kor-travel-shared-db-init-transport`(`:588`)는 어느 target의 service도
   등록된 `init_steps`도 아니다(`config/docker-targets.yml` — n150에서도 그랬다) → odroid에서는 설치 루트에서 `docker compose run --rm
   --no-deps kor-travel-shared-db-init-transport`로 1회 돌린다(`prod-deployment.md` §9.2 4a′; named `init_steps` 등록은 대안 — transport가
   Manager 앱 lifecycle에 들어올 때 함께). **대안 (b) "n150 공용 plane에 odroid code-server를 원격 등록"은 기각**: gRPC
   무인증 LAN 노출 + n150 PG LAN 개방 + C6c 잠금 해제 + compute log가 n150 webserver 로컬 파일이라 odroid run 로그가 **안 보인다**
   (`config/dagster-shared/dagster.yaml:38-42`, `LocalComputeLogManager`) + 한 instance가 두 호스트를 섞어 센다. (c) 혼합(transport만 (b))은 8 GB가 정말
   모자랄 때 재검토하되 (b)의 보안 비용은 그대로다. (a)의 비용은 UI 둘과 ≈0.7 GiB, 그리고 plane healthcheck가 **모든** location
   SERVING을 요구하므로(빈 workspace는 healthy, `docker-compose.yml:789-794`) 단계적 이전은 **workspace에 location을 하나씩 더하는**
   방식으로만 가능하다 → 결정 6 "플립 = 합류".
   **규칙(2026-10-16, T-MGR-NH): plane은 PG가 있는 호스트에서 돈다** — 둘은 같은 `dagster` target이라 배치가 하나다(나누지 않는다).
   호스트 집합은 registry에 명시 목록으로 둔다(`docs/multi-host.md` NH-3).
4. **파생 규칙 R1~R7(값이 아니라 규칙을 고정한다).**
   - **R1** registry `connection:`의 host는 `{host}` 자리표시 — 렌더 호스트 ∈ 컨테이너의 host 집합이면 `127.0.0.1`, 아니면 그
     집합의 (단일) addr. `all` 컨테이너(PG·RustFS·cAdvisor)는 항상 `127.0.0.1`. 설명 문자열 항목(S3)은 대상이 아니다.
   - **R2** 내부 target(Map/PinVi)의 consumer env는 **compose 기본값을 커밋된 파생물로** 둔다. 대상은 줄 번호 열거가 아니라
     **규칙**이다: "형제 서비스 포트(`12501`·`14001`·`14101`)를 기본값에 가진 **모든** compose env(비활성 `legacy-dagster` profile
     포함 — `compose config`는 profile을 가리지 않고 보간한다)". 파생 테스트(B-6)는 렌더된 compose를 **스캔**해 그 집합을 찾고
     registry 계산값과 대조한다 — 지정 줄만 보면 하나를 빠뜨려도 초록이다. 오늘 그 집합은 **7곳**: geo
     `KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_BASE_URL: ${KOR_TRAVEL_MAP_DOCKER_GEO_BASE_URL:-http://<host(geo)>:12501}` **4곳**(`docker-compose.yml:1590`
     map-api, **`:1735` map code-server** — MOIS/geocode run을 실제로 돌리는 서비스, `:1827`·`:1934` legacy webserver/daemon), transport
     `${KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_BASE_URL:-http://<host(transport)>:14001}`(`:1744`), PinVi ETL `:2142`를 같은 모양의
     `${PINVI_KOR_TRAVEL_WEATHER_BASE_URL:-http://<host(weather)>:14101}`로(**2026-10-14 잠정 시행으로 대체**: 소비자 포트 geo `12501`·transport API gateway `12301`·weather `12201`, 집합 8곳(geo 5 — Map 4·pinvi-api 1, transport 1, weather 2 — PinVi ETL·pinvi-api), n150 workspace digest `fbd0eadc90829753`(weather·transport 제외 4 location → **2026-10-15 `4461abc13cce9c4f`, geo도 제외 3 location**) — ADR-58 "잠정 시행".), **그리고 pinvi-api 블록(`:1943-2018`)에 같은 변수를
     추가**한다(없으면 weather 플립 뒤 PinVi 여행 날씨가 조용히 빈다 — S17). 플립 PR이 `<host(x)>`를 `127.0.0.1`에서
     `192.168.1.13`으로 **그 집합 전부** 바꾼다(geo 플립이 `:1590`만 바꾸면 map code-server는 loopback에 남아 n150 geo-api stop 뒤 모든
     geocode run이 connection refused — 테스트가 그것을 빨갛게 만들어야 한다). root `.env`의 재정의는 `ktdctl targets validate`가 파생
     기대값과 다르면 거부한다. 외부 저장소 값(concierge env, transport `.env.prod`)은 Manager가 쓰지 않고 기대값만 문서화한다.
   - **R2 보간 범위 예외(2026-10-25)**: 쌍 재구축은 정본 Map·PinVi 폐포만, 신뢰 설치의 일반·CLI 전용 모드 사전검사는 후보 release의 모든 host-local 소유 서비스 폐포만 보간한다. 제외된 off-host 서비스의 필수 env 검사는 이 두 경로에서 생략하지만 선택 종속성/도달 자원/필수 env와 전체 원문·환경 identity는 유지한다. 일반 전체 검증은 기존대로다. 일반 설치도 제외된 off-host 필수 검사를 생략하며, 기존 서비스 생명주기·health·복구는 보존한다. 디스크 계약이나 mutation 권한 확대는 없으며 [상세 규약](host-compose-scope.md)을 따른다.
   - **R3** 자기 식별 `KTDM_HOST`는 **운영 모드에서만 강제**한다. 운영 모드 = trusted installer가 만든 release 아래 실행
     (`/opt/kor-travel-docker-manager/.ktdm-source-revision` 존재 — `services/compose_references.py:33`, `services/registry.py:129-132`,
     `docs/prod-deployment.md` §3). 운영 모드에서 `KTDM_HOST`가 비었거나 `hosts[KTDM_HOST].addr`가 호스트 IPv4 집합에 없으면 거부
     (빈 env가 가드를 뚫지 못하게). 비운영(CI·개발·isolated plane)은 명시 시에만 검사하고 미설정이면 default host — 기존 하네스
     무변경.
   - **R4** 생성·변경 명령(`ensure`/`start`/`restart`/`db-backup`/`pin`/C6c)은 `KTDM_HOST ∈ target의 host 집합`일 때만(`all`은 항상
     통과). `stop`·`logs`·`status`는 **로컬 소켓에 있는 컨테이너면 host 무관** — 판정은 Docker SDK로 그 컨테이너명이 조회되는지
     (효과 기반, label 없음). 원격 target의 `status`는 `connection`이 `http(s)://`인 서비스를 **전부** HTTP probe하고 결과를 세 값으로
     구분한다 — `up`(2xx/3xx)·`down`(응답은 있으나 비정상)·`unreachable`(connect timeout/거부); `http(s)://`가 아닌 항목(설명 문자열·
     gRPC·DB)은 `remote(not probed)`. registry에는 방화벽 개방 여부 필드를 두지 않는다(그 정보의 정본은 `docs/ports.md` 방화벽 집합이고
     Manager가 읽을 자리가 아니다) — 그래서 odroid의 HAProxy 전용 포트(`12505`·`12205`·`14002`·`12301`·`12305`·`11001`)는 n150 Manager에서
     `unreachable`이 **정상**이며 문서·UI가 그렇게 적는다(거짓 빨강 아님). `ktdctl targets validate --json`을 추가한다(transport 배포
     스크립트의 효과 검사용).
   - **R5** 호스트 좌표(`working_dir`·build context·bind)는 **호스트 상대** — 같은 경로 규칙을 odroid에 적용하고, 존재 대조는 오늘처럼
     `targets validate --check-coordinates` 옵트인(S4)이되 **자기 호스트 target에만** 건다(원격 target의 좌표는 이 호스트에 없는 것이
     정상). PGDATA bind 문자열 `/home/digitie/kor-travel-shared-data/pgdata`는 바뀌지 않고, odroid에서는 그 경로가
     NVMe(`/mnt/media/kor-travel/shared-data`)의 **fstab bind 마운트**다(symlink는 대안 — `/home/digitie`가 Samba `[homes]` 공유라
     symlink는 SMB 클라이언트가 지울 수 있고, 그러면 `ensure`가 eMMC에 빈 PGDATA를 만들어 조용히 initdb한다). 결박은 매 `ensure`
     프리플라이트가 `findmnt -T <bind 경로> -o SOURCE`를 root `.env`의 `KTDM_DATA_SOURCE_DEVICE`와 대조하는 **효과**로(미설정이면
     생략 — n150 무변경).
   - **R6** compose 파일은 **하나**다. 호스트별 차이는 root `.env`뿐(튜닝·이미지·비밀·workspace digest·`KTDM_PROD_URL_*`·`KTDM_HOST`).
     compose 리터럴 중 env로 파생시키는 것: PG 튜닝 수치(`${KTDM_PG_SHARED_BUFFERS:-1GB}` 꼴, 기본값 = 현재 n150 값
     `docker-compose.yml:265-291`; n150 compose에 없는 키는 결정 1 ⑦; `max_connections`는 compose에 **없다**(서버 기본 100) — 추가하지
     않는다; connlimit 45와 `max_locks_per_transaction=256`(결정 8 ⅰ)은 리터럴 그대로), PG 서버·db-init 6개 이미지(`${KTDM_POSTGRES_IMAGE:-postgis/postgis:16-3.5@sha256:8b33…}`·
     `${KTDM_POSTGRES_CLIENT_IMAGE:-postgis/postgis:16-3.5}` — 기본값은 현재 문자열 byte 그대로, odroid `.env`가 arm64
     `imresamu/postgis:16-3.5`를 준다), workspace bind 경로·digest. 커밋된 파생물로 고정하는 것: R2 consumer env 기본값(7곳)·
     Prometheus 타깃·workspace 파일.
   - **R7** compose `depends_on` 간선은 **양끝 서비스의 host 집합이 같을 때만** 둔다. tenant 간 의존은 런타임 REST 검증(health
     probe·fail-open 기동·`failure_kind`)으로 대체한다. T-MGR-01b가 `kor-travel-map-api → kor-travel-geo-api`(`docker-compose.yml:1535`)
     를 **삭제**한다 — Map은 `kor_travel_geo_preflight_required`(기본 false) fail-open 기동 경로가 있어 안전하다(Map 저장소:
     `packages/kor-travel-map-api/src/kortravelmap/api/app.py:700`의 분기, 설정은 `settings.py:164-176` — 설계 §7.2 R7 인용; Map 저장소
     기준이라 Manager head로는 검증하지 않는다). 같은 호스트에
     남는 간선(`map-api → concierge-api`, `pinvi-api → map-api`, `map-ui/map-cs → map-api`)은 그대로. 결박 테스트: registry로
     계산한 "호스트를 넘는 간선 집합 == ∅"(B-9). 이유: `ensure`는 `--no-deps` 없이 의존 closure를 올리므로(S16) geo 플립 뒤 n150
     `ensure map`이 geo-api·db-init-geo를 n150에 되살리거나 빈 `kor_travel_geo`를 재생성한다. R4는 target만 막고 closure는 못 막는다.
5. **파생 표면별 기제 — 런타임 파생과 커밋된 파생물을 구분한다.**

   | 표면 | 기제 | 결박 |
   |---|---|---|
   | registry `connection:`·probe(R1) | **런타임** 렌더(Manager가 registry를 읽는다) | 단위 테스트 |
   | compose env 기본값(R2 — 형제 포트를 기본값에 가진 env 전부, 오늘 7곳: geo 4·transport 1·weather 1 + pinvi-api 신설; **2026-10-14 잠정 시행으로 대체**: 소비자 포트 geo `12501`·transport API gateway `12301`·weather `12201`, 집합 8곳(geo 5 — Map 4·pinvi-api 1, transport 1, weather 2 — PinVi ETL·pinvi-api), n150 workspace digest `fbd0eadc90829753`(weather·transport 제외 4 location → **2026-10-15 `4461abc13cce9c4f`, geo도 제외 3 location**) — ADR-58 "잠정 시행".), `config/prometheus/prometheus.yml`, `config/dagster-shared/workspace.<host>.yaml` | **커밋된 파생물**(리터럴 `192.168.1.13` 포함) — compose·정적 YAML은 registry를 읽지 못한다(S10). `workspace.yaml`과 같은 선례(`docker-compose.yml:789-794`) | 파생 테스트가 기대값을 `hosts:`+`host:`에서 계산해 파일과 대조(B-5·B-6·B-8); 플립 PR이 파생물을 빠뜨리면 빨갛다 |
   | root `.env` | 호스트별 값(비밀·튜닝·digest·`KTDM_HOST`·`KTDM_PROD_URL_*`) | `targets validate`가 파생 기대값과 다른 재정의를 거부 |

**2026-10-15 T-MGR-02 구현 범위 정정.** 실제 registry 배치를 기준으로 각 호스트 shared location은3개씩이다.
아래 원계획의 빈 odroid/6개 default 가정과 Geo1·Weather2 일괄 조정은 현재 구현에 적용하지 않는다.
workspace는 선언된 N개 호스트에서 유도하고 default alias를 유지한다. dagster.yaml은 이번 단계에서 byte 불변이다.
사용자는 후속 실측을 근거로 튜닝 변경도 허용했으나 같은 수집량·freshness 비교 전에는 임의 병렬도 축소를 하지 않는다.
cutover는 root 환경을 별도 파싱하지 않고 기존 frozen/resolved mount source와 두 env digest를 그대로 사용한다.

6. **host 플립 = workspace 합류; `workspace.{n150,odroid}.yaml` 두 파일 커밋 + compose 보간.** 파생기(`runtime_topology.py`)에
   host 필터를 더해 `workspace.<host>.yaml` = `control_plane: shared` **이고** `target.host == host`인 location(host 값은 계속
   `127.0.0.1`, S7 불변). 별도 선언 필드 없음. T-MGR-02 직후 `workspace.odroid.yaml`은 `load_from: []`, `workspace.n150.yaml`은 오늘
   `workspace.yaml`(6 location: geo 12503·conc 12603·map 12703·pinvi 12803·weather 14106·transport 14005)과 **byte 동일**. compose의 두
   bind(`docker-compose.yml:832,902`)를 `./config/dagster-shared/workspace.${KTDM_HOST:-n150}.yaml:/opt/dagster/dagster_home/workspace.yaml:ro`
   로 — 컨테이너 안 경로가 그대로라 healthcheck digest 비교(`:847,911`)와 cutover의 컨테이너 내부 읽기(`scripts/dagster-shared-cutover.sh:424`)
   는 불변. 바뀌는 참조 4곳: cutover `:168,394,764`(호스트 파일 경로 — 셸이라 root `.env`의 `KTDM_HOST`를 읽고 미설정이면 n150),
   liveness 테스트 `backend/tests/test_dagster_daemon_liveness_contract.py:218`(`workspace.` 접두). digest env:
   `KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST: ${KTDM_DAGSTER_WORKSPACE_DIGEST:-8a86a75219b7938d}`(기본 = n150 파일; B-7; **2026-10-14 잠정 시행으로 대체**: 소비자 포트 geo `12501`·transport API gateway `12301`·weather `12201`, 집합 8곳(geo 5 — Map 4·pinvi-api 1, transport 1, weather 2 — PinVi ETL·pinvi-api), n150 workspace digest `fbd0eadc90829753`(weather·transport 제외 4 location → **2026-10-15 `4461abc13cce9c4f`, geo도 제외 3 location**) — ADR-58 "잠정 시행".). odroid root `.env`가
   `sha256sum config/dagster-shared/workspace.odroid.yaml | cut -c1-16`을 준다 — 플립 PR마다 바뀌므로 플립 절차에 "odroid Manager 같은
   sha 재설치 + `.env` digest 갱신 + `targets validate`" 단계를 둔다. **대안 "설치 시 렌더"(trusted installer가 workspace를 고정
   경로로 렌더, 참조 0곳 변경)는 기각** — ADR-51 "installer에 로직을 더하지 않는다"; 누락은 validate(사전)와 healthcheck exit
   (사후) 두 겹으로 드러나므로 보간이 더 단순하다. 플립 PR의 n150 비용: `workspace.n150.yaml`이 바뀌어 digest 기본값이 바뀌고
   n150 `ensure dagster`가 daemon/webserver를 재생성한다(tick 공백 ≈2 min) ×3; 코드서버는 재생성되지 않는다(workspace digest env는
   daemon·webserver 2곳뿐). 결박: `workspace.n150.yaml ∪ workspace.odroid.yaml == registry shared location 집합`(교집합 ∅, B-5);
   "합류 target이 있으면 plane이 `all`에"(`test_dagster_shared_workspace_is_derived.py:605-608`)는 호스트별 `all` 집합에 같은 규칙으로.
7. **`dagster.yaml`은 한 벌, location 상한 조정은 T-MGR-02에서 1회.** `max_concurrent_runs`·`tag_concurrency_limits[].limit`는
   dagster 1.13 instance 스키마에서 `Field(int)`라 env 파생이 불가하다. 호스트 보호는 `tag_concurrency_limits`의 **location 값**으로
   충분하다(`config/dagster-shared/dagster.yaml:57-94` — `dagster/code_location` 항목은 `:73-94`): geo **1**, weather **2**(n150 실측 매시 run p95 < 5 min일 때, 아니면 1),
   transport **3**(그대로), map/pinvi/concierge·`max_concurrent_runs: 12` 불변 — 이동 뒤 n150에는 그 location이 없어 무해하고
   odroid의 실효 상한은 1+2+3=6. **플립 PR마다 조정하지 않는다**: instance digest 리터럴 7곳(S12)과
   `backend/tests/test_dagster_shared_config.py`가 대조하므로 PR마다 바꾸면 n150 plane·코드서버 전부 재생성이 3회다. 한 번에 바꾸면
   1회. T-MGR-02에서 7곳 리터럴을 YAML anchor 하나(`x-ktdm-instance-digest`)로 합친다(권장). `max_runtime_seconds 21600`은 바꾸지
   않는다(geo 장기 job은 이미 `dagster/max_runtime` 24 h 태그 — `dagster.yaml:137` 주석의 태그 사용 테넌트 목록(PinVi·weather·transport)에
   geo가 빠져 있으니 T-MGR-02의 1회 수정에서 주석만 함께 고친다; `mv_refresh`만 geo T-GEO-02에서 결정). `legacy-dagster` profile은
   재활용하지 않는다. 두 plane은 같은 체크아웃·같은 `docker/dagster-host/Dockerfile`에서 **호스트별 arch로** 빌드한다(같은 sha).
   **2026-10-26 좁은 정정(호스트 상한 보존).** 위 단일 기본 YAML과 location 정책은 유지한다. 현재 n1506/Odroid5를 설치·후속 수렴이 보존하도록 `hosts.dagster_max_concurrent_runs`를 정본으로 추가한다. 후속 RO 대조에서 확인한 Odroid의 기존 Geo1·Weather3·external_weather2·slow1과 WARNING도 같은 hosts의 typed 태그/로그 정책으로 보존한다. 동일 identity만 교체하고 새 slow는 더하며 기본 나머지 목록과 새 Concierge 안전 상한은 유지한다. override 없는 n1506은 원 bytes/path/digest 그대로, 다른 effective 구성은 root 소유 내용 주소 파일을 기존 G 아래 명시 준비한다. 별도 수기 YAML·임의 patch·새 상한 튜닝·PG 정책·부팅 마운트 조건은 추가하지 않는다. 모든 Manager consumer와 외부 공식 caller는 이 한 결과를 사용한다. 외부 caller가 Manager G 전체를 소유하는 것은 아니므로 alias 전환의 잔여 경합과 설치 선행 순서를 [기능 계약](host-dagster-instance-config.md)에 명시한다. 구현·순수 회귀와 운영 적용 수용은 구분한다.
8. **PG·메모리 정책.** (ⅰ) odroid 튜닝(env 파생, 기본값 = n150 `docker-compose.yml:265-291`의 현재 값): `shared_buffers 1GB`(**실제 odroid 호스트 compose는
   `768MB`** — 2026-12-11 실측, ADR-71),
   `effective_cache_size 2GB`(n150 1536MB), `work_mem 16MB`(n150 64MB), `maintenance_work_mem 256MB`, `max_parallel_workers 2`/`_per_gather 1`,
   `effective_io_concurrency 200`(fio 뒤 확정), `checkpoint_timeout 900`, `wal_compression zstd`(**2026-12-11 ADR-71이 대체 — `lz4`, 그리고 `max_wal_size 8GB`**), `autovacuum_max_workers 2`;
   **`max_locks_per_transaction=256`은 env 파생이 아니라 두 호스트 같은 리터럴**이다(2026-10-13 #471 — 공유 lock table은 cluster 전역 한
   벌이고 크기는 그 instance에 붙는 테넌트의 가장 큰 트랜잭션이 정한다; 호스트마다 다르게 둘 근거가 없다. odroid의
   `autovacuum_max_workers 2`는 MaxBackends를 1 줄일 뿐이다, onboarding §6.1 C10) — 앞 목록 중 뒤의 여섯
   키는 n150 compose에 **없어서**(서버 기본값으로 돈다) env 파생 줄을 새로 넣으면 n150 렌더에 `-c` 줄이 생긴다: 기본값 = PG 16 서버
   기본값(8/2/1/300s/off/3)으로 효과 0, 결정 1 ⑦의 허용 diff. 대안 "odroid PGDATA에 `ALTER SYSTEM`(postgresql.auto.conf)로만 두기"는
   compose·`.env` 밖의 손 상태라 기각(단일 정본). `shm_size 1gb`·`init: true`·exec healthcheck(ADR-52) 동일. (ⅱ) **`mem_limit`는 호스트별 값이다 — odroid 값이고 n150은 현재 상태 그대로**(설계 §5.3: PG `mem_limit` n150 "없음" /
   odroid "4g(가드)"). odroid: PG **4g**(OOM 가드이지 하드 캡이 아니다 — 하드 캡 2.5g/3.5g은 §14-14 대안, 유휴 때 빈 RAM을 캐시로
   못 쓴다), geo cs **2g**·`pids_limit 1024`, weather cs **1.5g**(초과 시 배치 축소). n150: PG·geo cs 없음(`docker-compose.yml:254-279`·
   `:2442` 블록에 `mem_limit` 없음 — S19), weather cs 4g(`:2882`) 그대로. 자리는 R6대로 env 파생(`${KTDM_PG_MEM_LIMIT:-…}` 꼴, 기본값
   = n150 현재 상태와 **효과 동일** — "없음"을 기본값으로 표현하는 형태는 T-MGR-03이 정한다)이고 odroid root `.env`가 값을 준다.
   (ⅲ) **OOM 희생자 정책(리터럴, 두 호스트 동일)**: `oom_score_adj` PG **-800**, plane daemon/webserver **-600**, weather cs
   -500 유지, geo cs·transport cs 0 — 호스트 OOM이 PG backend보다 run worker를 먼저 고르게 한다(backend 하나가 죽어도 postmaster가 전
   backend를 재시작해 세 API·세 code-server·plane이 동시에 끊긴다). (ⅳ) **memswap 정책(리터럴 규칙, 두 호스트 동일)**: Docker 기본 `--memory-swap`(= `mem_limit` 2배)이 실제로 적용된다 →
   **`mem_limit`가 있는 서비스마다 `memswap_limit = mem_limit + 1m`**(swap 1 MiB; 상한 없음이면 둘 다 `0`). **2026-12-12 정정**(I1
   적대 리뷰 P1·T-MGR-MEMSWAP-SYSTEMD): 처음 규칙 `memswap_limit == mem_limit`(swap 0)는 두 호스트(cgroup v2·systemd cgroup driver —
   odroid "cgroup v1"은 잘못 적은 것)에서 swap을 끄지 못한다. runc가 swap 0을 "설정 안 함"으로 보고 scope 속성 `MemorySwapMax`를
   `infinity`로 남겨, `systemctl daemon-reload` 같은 systemd 재적용 뒤 `memory.swap.max=max`(무제한)가 됐다. 1 MiB는 속성으로 실려 남는다
   (일회용 재현·실측 `docs/memswap-systemd.md`). compose 보간은 더하기를 못 해서 호스트별 상한은 `KTDM_*_MEM_LIMIT`·
   `KTDM_*_MEMSWAP_LIMIT` 한 쌍이고, Manager가 렌더한 문서에서 관계를 검사해 어긋나면 거부한다(`services/memswap_policy.py`). PG·geo cs는
   odroid에서만 limit이 생기고, weather cs는 n150 4g/odroid 2560m 각각. 이것이 없으면 "limit 초과 = OOM = run FAILURE"가 성립하지 않고
   swap을 먼저 먹는다. (ⅴ) **transport code-server는 transport 저장소 compose의 서비스**(`docker-compose.shared.yml`; Manager compose에는 없다 —
   `config/docker-targets.yml:671-`의 외부 project)이므로 그 `mem_limit 1.0g`·`oom_score_adj 0`·`memswap_limit = mem_limit + 1m`는
   transport ADR-014의 몫이다 — Manager T-MGR-03은 PG·geo cs·weather cs(+ 같은 규칙에 걸리는 Manager compose의 다른 `mem_limit`
   서비스)만 다룬다. Manager systemd `MemoryMax=300M`. (ⅵ) swapfile
   4 GB `/mnt/media/kor-travel/swapfile`(NVMe, `dd`, `vm.swappiness=10`)만 — zram 없음; memswap 정책 때문에 swapfile은 limit 없는
   프로세스(OS·보존 서비스·Manager)만 흡수하는 **호스트 OOM 전 완충**이다. (ⅶ) geo 백업·restore drill은 odroid에서 **off**(재로드
   원칙과 일치; drill 2 h+/일 회피), weather 백업 role은 추가하지 않는다(S14), transport 3일 백업은 odroid cron으로 옮기는 것을
   추천(**§14-7 소유자 결정 전 추천값** — 대안 "아무것도 안 함").
9. **ARM64 이미지 — odroid 현지 빌드, 레지스트리 없음, 내용 해시 태그에 arch 없음.** (**"현지 빌드"는 2026-11-24 소유자
   결정·ADR-67로 대체**: 운영 박스 빌드 금지 — WSL에서 arm64로 교차 빌드해 tar로 옮긴다. 레지스트리 없음·태그 규칙은 그대로.) 호스트는 실측 aarch64이므로 arm64는 조건부가
   아니라 필수다. n150에 binfmt가 없어 QEMU 교차 빌드는 쓰지 않고, 레지스트리는 호스트가 셋 이상일 때 재검토. 태그 규칙은
   n150과 동일(`latest-main`·`rel-<sha>`·내용 해시) — 두 호스트가 **같은 tag로 다른 arch 내용**을 갖는다. 이것은 **레지스트리가
   없을 때만 안전**하므로 레지스트리 도입의 선결 조건으로 기록한다. 기존 digest 핀은 제거하지 않고 odroid는 root `.env`·태그
   완화 + 효과 검사(`ensure` 프리플라이트가 이미지 `.Architecture` == 호스트 arch)로 간다. PG는 `imresamu/postgis:16-3.5`(공식
   `postgis/postgis`에 arm64가 없다; `pg_isready` 경로 동일 여부는 설치 때 확인). 남은 미검증은 이미지 **내용물**(base digest가
   manifest list인지, dagster-host 잠금본의 aarch64 wheel, Playwright arm64 Chromium)이다.
10. **SSH·비밀·offbox.** Manager 간 SSH 없음. 사람 접속은 WSL 직결 키 로그인(2026-10-13 실측 성공; n150 ProxyJump는 보조).
    **odroid 비밀번호 SSH off는 전제**(키만). root 작업은 NOPASSWD sudo(소유자 설치 완료). 호스트마다 root-0600 `.env` 하나,
    값 집합이 다르다(odroid: geo/weather/transport·odroid PG·plane 비밀, `KTDM_HOST=odroid`, PG 튜닝·이미지, workspace digest,
    호스트별 `KTDM_PROD_URL_DAGSTER/_GEO*/_WEATHER*`, `KOR_TRAVEL_DAGSTER_UI_PASSWORD`). 두 파일에 같은 값은 Map→geo API key,
    Map→transport service token 둘 — 동기화 기제 없이 효과(401/404)로 드러난다(B U-2). `offbox-sync`는 push 모델(S8) 그대로 두되
    **odroid→n150 push만**, n150 쪽 `authorized_keys`를 forced-command(`rrsync` 쓰기 전용 경로 `<backup root>/odroid/`)로 묶는다 —
    LAN에 열린 호스트가 n150(백업·pin registry의 집)에 들어가는 상시 키를 갖지 않게. n150→odroid push는 하지 않는다.
    **호스트 래퍼 스크립트의 정본 위치**(2026-12-12 정정: 설치는 래퍼가 아니라 `prod-deployment.md` §3 블록만 정본이다 — `install-mgr.sh`가
    박은 wheelhouse 기본값이 pin된 pip를 놓쳤다): n150 홈의 `~/preflight.sh`·`~/guarded-rb.sh`(옛 `~/install-mgr.sh`는 퇴역)는 저장소 밖 호스트 사본이다
    (메모리 `manager-site-packages-lags-source`·`preflight-before-n150-mutations`). odroid에는 **같은 모델로 홈 사본**을 두는 것을
    추천한다(최소 변경; `preflight.sh`는
    n150 특유의 검사(공용 plane·Map/PinVi)를 빼고 §9.5의 odroid 효과 검사로 바꾼 사본). 저장소 `scripts/`로 승격(두 호스트가 같은
    파일을 설치본에서 실행)은 대안 — 선택은 §14-30(이 ADR에서 추가). 어느 쪽이든 ADR-51대로 installer 자체에는 로직을 더하지 않는다.
11. **관측은 (b) n150 중앙 Prometheus + 1단계 federate.** odroid에는 exporter만(cAdvisor 12103, node_exporter 신설 — 포트는
    `docs/ports.md` 절차, 후보 12106; n150에도 node_exporter 추가). n150 `config/prometheus/prometheus.yml`은 **커밋된 파생물**
    (B-8): job `cadvisor-odroid`·`node-odroid`·`weather-code-server`(14103)·`ktdm-odroid`(12901)·`weather-federate`(odroid weather
    Prometheus 14104 `/federate`, `weather_*`+`ALERTS`). weather-api 14101 `/metrics`는 1단계에서 직접 scrape하지 않는다(bearer
    토큰 중복 회피) — weather Prometheus의 rule이 weather 체크아웃 bind(`config/docker-targets.yml:965-971`)라 n150 체크아웃을
    지우면 정본이 사라지므로 즉시 퇴역은 하지 않는다(2단계 퇴역 시점은 §14-11). Grafana 하나(n150), `labels: host=odroid`.
    rule: `count(up{host="odroid"}) == N ∧ 전부 1`(전부 0은 다운뿐 아니라 **DHCP 임대 변경** 의심), `node_filesystem_avail_bytes
    {mountpoint="/mnt/media"} < 100 GiB`·`{mountpoint="/"} < 10 GiB`, 시계 rule `node_timex_sync_status == 0 ∨ |node_time_seconds −
    timestamp| > 5`(federate 샘플이 odroid 타임스탬프를 달고 와 out-of-bounds로 조용히 버려지는 경우를 먼저 설명한다).
    Alertmanager는 두지 않는다.
    **NOTE(2026-10-16, T-MGR-NH):** 위 rule·federate job은 아직 `config/prometheus/`에 없다(파생된 것은 scrape 타깃뿐). 결정 10의
    offbox 방향과 이 결정의 "중앙 = n150"은 **오늘은 관례에 따른 역할**이다 — registry 필드가 없고, N-호스트 일반화에서도
    deferred다(`docs/multi-host.md` §5).
    **NOTE(2026-12-03, ADR-70):** `weather-federate`와 "weather-api는 직접 scrape하지 않는다"는 ADR-70으로 대체 — 중앙 Prometheus가
    weather API를 bearer secret으로 직접 수집하고 weather 규칙 사본을 평가하며, 발화는 수집 경보가 보낸다(Alertmanager는 여전히 없다).
12. **Manager 범용성 원칙(소유자 반복 지시).** 호스트 이름·주소·odroid 특유의 값을 코드에 리터럴로 박지 않는다 — 주소는 registry
    `hosts:` 한 곳, 자기 식별은 `KTDM_HOST` 하나, 호스트 차이는 root `.env`의 env 파생(기본값 = n150 값)과 rendered 모델 파생,
    검증은 효과 기반 런타임 검사(IPv4 집합·`findmnt` 장치·이미지 arch·`docker compose config` 렌더 성공·컨테이너명 조회)로 한다.
    새 게이트는 ADR-50 "먼저 멈춘다"를 따른다 — 결박은 값이 아니라 규칙(R1~R7)을 고정하고, 파생물은 테스트가 registry에서 다시
    계산해 대조한다.
13. **이전 순서와 게이트.** transport → weather → geo, 각 target의 `host:` 플립은 **그 단계의 PR**(T-MGR-06 ×3)이고 플립 직전에
    n150의 그 code-server를 **먼저 멈춘다**(이중 수집 금지). **geo 플립 조건(이 결정이 정본; 설계 §3.2 조건 (3)에서 옮김)** — n150 geo
    무거운 run 중 anon ≤ 산식 상한(7.5 − 목표 여유 − 6.35; 여유 0.2면 **0.95 GiB**, 여유는 §14-12), swapfile 활성, cgroup 효과 검사
    PASS, 백업·drill off, weather 7일 정상 상태 — 을 전부 통과할 때만 옮기고, 미달이면 n150 잔류(혼합 배치 ≈6.19 GiB — 모델이 그대로
    수용). 절차(전체 순서표·target당 절차)·체크리스트·해체는 `docs/prod-deployment.md` §9.2·§9.5·§9.6.

### 근거

- **정확성·단일 정본**: 주소가 한 곳(`hosts:`)에만 있고 나머지는 파생이다. 파생을 런타임(connection)과 커밋된 파생물(compose·
  YAML)로 나누는 이유는 compose가 registry를 읽을 수 없다는 **사실**(S10)이지 취향이 아니다 — 커밋된 파생물은 결박 테스트가 다시
  계산해 대조하므로 플립 PR이 하나라도 빠뜨리면 CI에서 빨갛다.
- **단순성**: 새 런타임 기제는 host 차원 하나다. 원격 Docker·Manager 간 SSH·레지스트리·installer 렌더·호스트별 compose/dagster.yaml
  두 벌을 전부 두지 않았다. compose 하나 + `.env` 차이는 오늘의 운영 모델(`.env`가 호스트 값의 자리)과 같다.
- **보안(ADR-50 순서대로 단순성 뒤)**: loopback 규칙(gRPC·PG·webserver·RustFS bind)을 어느 호스트에서도 바꾸지 않는다. 경계는
  bind가 아니라 인증·CIDR·호스트 방화벽이다(`docs/ports.md` "호스트 규칙"). (b)를 기각한 결정적 이유도 새 신뢰 경계(무인증 gRPC
  LAN 노출)다.
- **장애 격리**: odroid 다운 ≠ n150 plane(두 plane 사이 통신 없음). 오늘은 피호출자가 같은 호스트라 다운 시 RST가 즉시 오지만
  전환 뒤엔 SYN이 **타임아웃까지** 간다(Map geo 호출당 10 s, PinVi weather card ≈30 s 블록) — consumer 쪽 connect timeout 분리·
  회로차단은 Map ADR-110·PinVi·concierge ADR-50의 몫(교차 저장소).
- **실측이 결정을 바꾼 것**: cgroup v1 swap accounting on → memswap 정책; Samba `[homes]` 쓰기 가능 → symlink 대신 fstab bind;
  `docker compose` v2 부재 → 설치 단계 + 렌더 효과 검사 + 이질 major면 렌더 테스트 두 major; DHCP → OPNsense 예약 추천 +
  `up` 전부 0 신호; 호스트 방화벽 없음 → 정책 (가) "우리 포트만 제한, 그 외 accept"(보존 서비스 UDP 리스너 열거 없음,
  `flush ruleset` 금지); timesyncd가 이번 부팅에서 큐잉되지 않은 상태 → "재기동"이 아니라 **부팅 순서 사이클 해소(drop-in)** 선행.

### 결과(긍정)

- 포트·URL·컨테이너명·project명·bind 경로가 두 호스트에서 동일하다 — 사람과 문서가 외울 것이 "호스트만 다르다" 하나다. odroid
  점유 포트(TCP+UDP 실측) × 우리 집합 충돌 0(`docs/ports.md` "호스트 규칙").
- n150 렌더는 T-MGR-01a~05 전체에서 **결정 1의 허용 diff 목록 ①~⑨**만 바뀐다 — PG·geo cs에 n150에서 실효 `mem_limit`는 생기지
  않는다(테스트가 diff를 계산한다). isolated plane 하네스·C6c 테스트는 `KTDM_HOST` 미설정(비운영)에서 **무변경 통과**.
- n150이 디스크 ≈183 GB·메모리 피크·CPU를 돌려받고 공용 PG 13 DB → 9, Map/PinVi/concierge 코드서버의 디스크 대기 timeout 사망이
  줄어든다(가정 — 효과는 관측으로).

### 결과(부정)

- UI(Dagster webserver·Manager 대시보드)가 둘, root `.env`가 둘(교차 비밀 2개는 결박 없이 효과로만 드러난다 — B U-2), `ensure
  dagster`가 두 호스트에서 각각 돈다. 플립 PR 3건마다 n150 plane 재생성(≈2 min tick 공백)과 odroid Manager 재설치가 따른다.
- odroid 최악 동시 창은 RAM을 넘는다(여유 −0.35 GiB) — memswap 정책이 run FAILURE로 받고 재실행에 맡긴다. geo는 조건 미달 시
  n150에 남을 수 있다(혼합 배치).
- 같은 tag가 두 호스트에서 다른 arch 내용을 갖는다(레지스트리 도입 선결 조건). `imresamu/postgis`는 제3자 이미지다.
- geo·weather·transport의 n150 이력(highway 28 GB 등)은 보존하지 않는다(소유자 비범위). geo full load는 하루 창(12 h+ 추정)이고
  새 `data_token`이 Track 1 전량 재지오코딩(≈2.5 h+ 추정)을 유발한다(아래 "관계").
- 두 plane의 dagster 버전 차이는 허용하지만(통신 없음) 운영자가 두 UI를 본다.

### 관계 — Track 1(geo 주소 갱신 대응)과의 상호작용

Track 1(geo ADR-069·Map ADR-109·concierge ADR-49·transport T-045)은 Map·concierge Dagster 센서가 ≤5분마다 geo `POST /v2/dataset/version`을
폴링하고 릴리스마다 전 장소를 `GEO_HEAVY_POOL`(instance 전역 1) 직렬로 reverse 재호출한다. Track 2 뒤 그 호출은 전부 LAN
(RTT ≈10 ms)·공개 키 경로(loopback 신뢰 peer 면제 소멸)이며, **odroid 빈 호스트 full load + mv_refresh는 새 `data_token`을 내므로
geo 플립 9단계에서 Map/concierge URL을 `.13`으로 돌리는 순간 전량 재지오코딩이 걸린다**(≈2.5 h+ 추정; n150 dump 복원 지름길이면
토큰이 같아 0). 추천은 수용(새 소스로 적재했으면 재지오코딩이 정확성상 옳다)하되 9단계를 mv_refresh 완료 **다음 날** geo 야간 job
창 밖에서 실행하고 운영자 UI skip은 쓰지 않는다(§14-19). `GEO_HEAVY_POOL` 유지 근거는 "n150 디스크 대기"에서 **"odroid CPU
보호"**로 바뀐다(Map ADR-110에 기록). 센서 LAN 폴링은 새 inbound 규칙이 필요 없다(consumer/공개 API 집합 12501이 n150 addr를 허용).

### 바뀌는 테스트(구현 PR에서)

- 신규(이름은 각 T에서 확정): registry `hosts:` 로더(default 0·2개 거부, `addr` IPv4, unknown host 거부, `host:` 기본·`all`), R1 렌더
  (all 컨테이너 항상 loopback), R3(운영 모드 거부·빈 env 거부·비운영 통과), R4(생성 거부·stop 허용), R7(교차 호스트 간선 ∅ — 간선
  하나 일부러 남겨 빨갛게), workspace 호스트별 파생(합집합 == shared 집합, n150 파일 byte 동일), digest 기본값 == n150 파일,
  `targets validate` R2·digest 효과·`--json`, R2 커밋 파생물 == registry 계산값(B-6), Prometheus 타깃 == registry 계산값(B-8),
  `ensure` 프리플라이트(amd64 이미지 + arm64 가짜 호스트 → 거부; 장치 env 설정 + 다른 SOURCE → 거부, 미설정 → 통과; compose 플러그인
  부재 fixture → 거부), memswap("mem_limit 있는 서비스마다 memswap_limit == mem_limit" — 하나 빼면 빨강).
- 기존 변경: `backend/tests/test_dagster_shared_workspace_is_derived.py`(두 파일 + 호스트별 `all` 규칙),
  `backend/tests/test_transport_shared_bootstrap_contract.py:23`(이미지 == compose 기본값), `backend/tests/test_dagster_shared_config.py`
  (workspace digest env 기본값 형태 + instance digest 1회 갱신), `backend/tests/test_dagster_daemon_liveness_contract.py:218`(bind 문자열).
  불변: cutover 로직, C6c 테스트. isolated plane: `KTDM_HOST` 미설정 → default host로 무변경 통과 + odroid 프로필(3 location) 하네스
  한 번 더(두 프로필 합 6).
- 거짓 안심 금지: 거부는 **효과**(non-zero + 메시지)로 단언하고, 새 검사는 일부러 한 번 빨갛게 만든다.

### 열린 결정(설계 §14 번호 — 소유자)

2026-10-13 소유자 처리로 **닫힌 것**: §14-24 root 권한 방식(NOPASSWD sudo 설치 — 설계 권고 ⅰ; 설계 §11.1-3(c)가 권하지 않던
docker 그룹 추가도 함께 됐다 — Manager는 root systemd로 돌므로 운영 경로에는 영향 없음, 기록만), §14-5 중 접속 경로(WSL 직결 키
로그인 성립 — ProxyJump 불필요), §14-1 중 비root 선행 실측(arch·RAM·디스크·cgroup·Docker·시계·상주 서비스), §14-25 중 "동기화
자체"(됐다 — 남은 것은 부팅 순서 사이클 영속화 방식). **반쪽 상태 하나**: 설계 §14-24 ⅰ은 NOPASSWD를 "비밀번호 SSH off와 묶어서"
권했는데 NOPASSWD:ALL·docker 그룹은 됐고 `PasswordAuthentication no`(`prod-deployment.md` §9.1-3)는 아직이다 — 그때까지 LAN에서
비밀번호로 들어오면 곧바로 무비밀번호 root가 되는 창이 열려 있으니 §9.1-3은 시계와 무관한 단계라 **0 다음 바로** 한다.

**열린 것**(추천을 함께 적는다): §14-1 n150 선행 실측(geo cs·PG anon, weather hot set·매시 run p95, mv_refresh 소요 — 반나절) ·
§14-2 폐기 범위(parking-radar·Portainer만, Plex 정의 보관·Portainer 볼륨 유지·`prune` 금지; Plex·Samba·webvnc·8080·1994 보존) ·
§14-3 Dagster (a) 승인/(b) 기각 · §14-4 odroid plane 공개 host 이름(`weather-dagster.` 재사용 vs 새 이름 — `KTDM_PROD_URL_DAGSTER`
선행) · §14-5 비밀번호 SSH off·offbox forced-command·12905 허용 소스 · §14-6 odroid 현지 빌드 승인 + HAProxy LAN 주소 · §14-7 백업
대상(transport 3일만) · §14-8 geo ZIP 재확보·serving DB 직접 full load·dump 복원 지름길 허용 여부 · §14-9 Manager 로컬 체크아웃을
origin/main으로(선행 조건) · §14-10 Map UI BFF 경로(공개 host 유지 추천) · §14-11 관측 (b) 승인 + weather Prometheus 2단계 퇴역
시점 · §14-12 이전 순서와 geo 보류 조건의 **목표 여유**(추천 0.2 → anon ≤ 0.95 GiB) · §14-13 수집 공백 수용 · §14-14 PG 가드 4g
vs 하드 캡 · §14-15 swapfile 4 GB만 · §14-16 중단선(cgroup 효과 검사 실패 또는 NTP 사이클 해소 drop-in 불가/재부팅 2회 실패면
전체 보류; systemd 245 핀 상태의 Manager 단위 `MemoryMax`·`After=time-sync.target` 효과 포함) · §14-17 weather `RETENTION_AHEAD_DAYS`
· §14-18 `dagster.yaml` 한 벌 + 상한 1회(추천) · §14-19 Track 1 재계획 수용 · §14-20 odroid IP 고정(OPNsense DHCP 예약 추천) ·
§14-21 geo 공개 키 정책(VWorld 공용 키 폴백 유지 추천 — DB에 키가 하나라도 발급되면 폴백이 꺼지는 all-or-nothing) · §14-22
Docker data-root(B안: eMMC 유지 + PG·데이터 bind만 NVMe, 추천) · §14-23 Plex 공존 예산(전환·geo 야간 창에 트랜스코딩 없음,
Plex 라이브러리에서 `/mnt/media/kor-travel` 제외, 용량 상한) · §14-25 NTP 영속화 방식(timesyncd 유지 + 보존 unit drop-in으로
사이클만 끊기, 추천) · §14-26 compose major(Ubuntu `docker-compose-v2` 2.40 + `docker-buildx` 추천 vs docker.com 5.x — 이질 major면
렌더 테스트 두 major) · §14-27 systemd 245 핀 유지(추천) vs noble 정합 · §14-28 방화벽 정책 (가) 추천.

**이 ADR에서 추가한 열린 결정(설계 §14에 없음 — 1차 리뷰 2026-10-13):**
- **§14-29 odroid Manager 대시보드(`12905`) 유무.** 설계 §4.1·§4.3은 odroid에 dashboard `12905`를 두고 허용 소스를 "n150 +
  운영자 PC"로 적지만, prod 빌드 대시보드는 브라우저에서 `NEXT_PUBLIC_BACKEND_URL`(공개 host `manager-api.*`)로 API를 부르고
  (`docs/prod-deployment.md` §4·§5), 같은 표가 `12901`을 "n150 addr만"으로 닫고 HAProxy 전환표에 odroid용 `manager`/`manager-api` host가
  없어 **그 대시보드는 자기 API에 닿지 못한다**. 선택: **(가) odroid에는 backend만**(frontend 설치 없음; 운영은 `ktdctl`과 n150 Prometheus
  의 `ktdm-odroid` scrape, 대시보드는 n150 것 하나 — **추천**, 단순성) / (나) 대시보드를 두면 `12901` 허용 소스에 운영자 PC(또는
  HAProxy) 추가 + odroid 빌드용 `NEXT_PUBLIC_BACKEND_URL`·공개 host 2개(§9.4 행 추가). 결정 전까지 `ports.md`·`platform-topology.md`
  §10.1의 `12905` 행은 "(§14-29)" 조건부다.
- **§14-30 호스트 래퍼 스크립트 정본 위치**(결정 10): odroid 홈 사본(추천) vs 저장소 `scripts/` 승격.

### 후속

- T-MGR-01a~d·02~05(기제), T-MGR-06 ×3(플립 PR), T-MGR-07(문서 — 이 ADR과 `docs/*` 반영은 이 PR; `.env.example` 주석은 코드 T에서),
  T-OPS-01~03 — `docs/tasks.md`. 전부 origin/main 최신(≥ `094d397` — 이 ADR의 인용 줄 번호 기준)에서 브랜치한다(로컬 stale
  체크아웃 사용 금지; 설계의 "`08a515e` 이후"는 그 다음 커밋이 `094d397`이라 같은 뜻이다).
- (open) 실측 뒤에만 확정되는 값: `effective_io_concurrency`·`wal_compression`(fio·sysbench), weather location 상한 2 vs 1, geo
  `mv_refresh` 상한, cAdvisor per-container series 유무(cgroup v1), `imresamu` `pg_isready` 경로, base digest의 manifest list 여부,
  dagster-host 잠금본 aarch64 wheel, Playwright arm64 Chromium.
- (open) 이 ADR이 accepted가 되는 시점 = T-MGR-01a~05 머지 + n150 설치(렌더 변경이 **결정 1의 허용 diff 목록 ①~⑨** 안임을
  확인). 플립 PR이 끝나고 `docs/prod-deployment.md` §9.6
  해체까지 되면 ADR-47·ADR-54의 "범위" 문구와 `docs/platform-topology.md` §4·§5 현황 표를 갱신한다.

### 잠정 시행(2026-10-14 — 소유자 승인, T-MGR-01a~02 앞당김의 부분집합)

소유자가 geo·weather·transport를 odroid로 먼저 옮기고(n150의 weather·transport 컨테이너는 멈춤, 수집은 odroid 자체
Dagster) odroid의 포트를 **공개 대역으로 통일**했다 — geo `12501`(불변), weather `12201`(n150의 `14101`이 아니다), transport는
backend `14001`이 아니라 **API gateway `12301`**(gateway가 `/v1/service/exports/*`를 `192.168.1.14`에만 연다). 이로써 위
"포트를 하나도 바꾸지 않는다"(결정 1·`docs/ports.md` 호스트 규칙)는 이 세 소비자 origin에 한해 소유자 결정으로 대체됐다.
n150에서 깨진 둘을 고치는 최소 변경만 먼저 넣는다(계획 모델이 나중에 그대로 흡수하는 모양):

- **`hosts:` + target `host:`**(결정 1의 부분집합): `config/docker-targets.yml`에 `n150`(default)·`odroid`, weather·transport에
  `host: odroid`. 로더가 default 정확히 하나·IPv4 `addr`·알려진 `host:`를 fail-close로 본다. R1 렌더·R3 `KTDM_HOST`·R4 명령
  규칙·`all` 필터·`targets validate --json`은 **없다**(T-MGR-01a·01b) — 그래서 n150에서 `ensure weather`는 여전히
  weather 컨테이너를 n150에 되살릴 수 있다(`ensure all`은 아래 제외로 막힘; 운영자가 하지 않는다).
- **workspace 호스트 필터**(결정 6의 부분집합): 파생 workspace = `control_plane: shared` ∧ target이 default 호스트(n150).
  파일은 오늘처럼 `workspace.yaml` 하나(n150 plane만 붙인다) — weather `14106`·transport `14005`가 빠져 n150 plane healthcheck
  (모든 location SERVING)가 다시 초록이 된다. `workspace.{n150,odroid}.yaml` 두 파일·`${KTDM_HOST}` bind·digest env 파생은
  T-MGR-02 그대로 남는다. `dagster.yaml` location 상한은 불변(결정 7 — 없는 location의 상한은 무해).
- **R2 소비자 기본값(8곳)**: Map geo 4곳 `http://192.168.1.13:12501`, transport `http://192.168.1.13:12301`, PinVi ETL weather를
  리터럴에서 `${PINVI_KOR_TRAVEL_WEATHER_BASE_URL:-http://192.168.1.13:12201}`로, pinvi-api에 같은 변수 추가(S17), 그리고
  pinvi-api에 `PINVI_KOR_TRAVEL_GEO_BASE_URL`(odroid geo, 소유자 "pinvi geo 연동해")·`PINVI_KOR_TRAVEL_GEO_API_KEY`(빈 기본값 —
  odroid geo `ops.public_api_keys` 전용 키는 root `.env`, PinVi 쪽 짝 PR이 설정을 더한다).
  결박은 렌더 스캔(`backend/tests/test_consumer_origin_defaults.py`) — 형제 → 소비자 포트 표만 테스트에 있고 호스트는
  registry `host:`에서 파생한다. ~~geo는 소비자가 호스트보다 앞선다~~ — **2026-10-15 geo도 `host: odroid`**(아래 "geo
  workspace 제외")라 테스트의 geo 재정의는 없어졌다. 포트 표를 R1 계산으로 바꾸는 것·`.env` 재정의 거부는 T-MGR-01c.
- **`all`에서 weather 제외**: weather에 `excluded_from_all: true`, n150 `all.include`에서 뺐다 — n150 `ensure all`이 지운 DB로
  weather를 다시 세우지 않게. target 자체(상태·로그)는 남는다. `hosts:`에 `all`은 예약어(infra `host: all`)라 로더가 거부한다.
- **T-MGR-NH가 없애야 할 2-호스트 가정**: (ⅰ) workspace 파생의 "default 호스트 = 이 plane" 필터(파일 하나, n150 고정),
  (ⅱ) ~~소비자 origin 테스트의 geo 호스트 재정의 표~~(2026-10-15 제거됨), (ⅲ) weather의 `excluded_from_all`(호스트별 `all` 필터로 대체),
  (ⅳ) 소비자 포트 표(호스트별 포트가 다르다는 사실을 registry가 갖게 — T-MGR-01c와 함께), (ⅴ) 소비자 origin 테스트의
  "consumer는 default 호스트에서 돈다" 가정(`_expected_origin`이 default → `127.0.0.1`), (ⅵ) Prometheus odroid job 주소
  리터럴(#474, T-MGR-04).
- **geo workspace 제외(2026-10-15 소유자 결정)**: n150 geo code-server(`127.0.0.1:12503`)를 멈췄더니 n150 공용 daemon·webserver가
  "code servers not serving: ['kortravelgeo_dagster.definitions']"로 unhealthy가 됐다(운영자 preflight 차단). geo target에
  `host: odroid` → 같은 파생 규칙으로 n150 `workspace.yaml`에서 빠지고(남는 것 concierge·map·pinvi 3 location, digest
  `4461abc13cce9c4f`), 소비자 origin 테스트의 geo 재정의가 군더더기로 빨개져 지웠다. **geo Dagster는 2026-10-15부터 odroid의 plane에서 돈다**(schedule·sensor는 현재 STOPPED — 켜는 시점은 odroid 부하를 보고 정한다)(n150 code-server 02:42Z 정지, odroid `127.0.0.1:12503`이 odroid
  자체 workspace에 02:52Z 합류 — Manager 밖, 호스트 측 구성; Manager가 그 workspace를 파생하는 것은 T-MGR-02). geo는 `all.include`에 남긴다 — `map`이 `depends_on: [geo]`라 `ensure all`·`ensure map`
  폐포가 어차피 geo를 담는다(그 간선 삭제는 R7, T-MGR-01b; 그 전까지 n150 `ensure map`은 n150 geo 컨테이너를 되살린다 —
  workspace에는 없으므로 이중 적재는 없다). Map/PinVi pinned 수렴(`wanted`)은 map·pinvi location만 보고, fence·소유자 파생
  (`installed_location_owners`)은 workspace에 있는 location만 검사하므로 geo가 빠져도 바뀌지 않는다.

---

## ADR-59: Map의 Valkey(`kor-travel-map-valkey`)를 Manager가 n150에 띄운다 — loopback 전용, `.env` 비밀번호, 백업 없음

- 상태: superseded — Map이 이 저장소를 쓰지 않아 #750이 서비스를, #753이 감시를 지웠다(소유자 결정 2026-12-22). Map의 주소 조회 캐시로 다시 쓰기로 했고, 지금 상태는
  [docker-management.md](docker-management.md) §7.3b
- 날짜: 2026-10-23
- 결정자: 소유자(방향 — Map ADR-114 이행 2단계), Claude(구현)

### 컨텍스트

Map ADR-114(2026-10-23)는 weather·transport의 현재·예보 상태(와 weather 하루 세 구간 요약 14일)를 Map이 PostgreSQL이
아니라 메모리 DB(Valkey)에 들게 했다. 쓰는 것은 Map Dagster run worker(code-server의 자식)이고 읽는 것은 Map API다 — 두
프로세스가 같이 보는 저장소가 필요하다. 이행 순서 2번이 "Manager: Valkey 서비스 추가(n150)"다. 규모는 예상 0.2~0.5 GB,
원천(weather·transport)에서 다시 받을 수 있는 데이터다.

### 결정

`kor-travel-map-valkey`(Valkey 9.0, BSD)를 Manager compose의 `map` target 서비스로 둔다.

1. **접근.** host network에서 `--bind 127.0.0.1 --port 12704`(Map 대역의 빈 자리, `docs/ports.md`). `ports:`는 두지 않는다.
   접속은 `requirepass`로 막는다. URL을 받는 것은 Map API와 Map Dagster code-server 둘뿐이다.
2. **비밀번호.** root `.env`의 `KOR_TRAVEL_MAP_VALKEY_PASSWORD` 하나가 원천이다(`:?` — 없으면 compose 렌더가 실패하고,
   설치기가 flip 전에 그것을 본다). compose 최상위 `x-map-valkey-url` 앵커가 그 값으로
   `KOR_TRAVEL_MAP_VALKEY_URL=redis://:<pw>@127.0.0.1:12704/0`을 만들고 두 소비자가 그 앵커를 참조한다. Valkey에는
   `VALKEYCLI_AUTH` env 하나로 들어가고, 기동 스크립트가 그것을 **stdin 설정**(`valkey-server -`)으로 넘긴다 — argv에는
   남지 않는다(n150 `/proc`은 hidepid가 없어 호스트의 누구나 argv를 읽는다). 값은 URI unreserved 문자만 받는다(URL에
   그대로 들어가므로 — 공용 Dagster app 비밀번호와 같은 규칙). 어기면 Valkey가 기동을 거부한다(exit 64). 기동
   스크립트는 `exec` 전에 `VALKEYCLI_AUTH`를 지워 서버 프로세스의 environ에도 남기지 않는다.
3. **메모리·지속성.** `maxmemory 1gb` + `noeviction`(넘치면 조용히 지우지 않고 쓰기를 실패시킨다), `mem_limit`·
   `memswap_limit` `1536m`(fork copy-on-write 여유, swap 없음). **RDB만**(`save 900 1`, `appendonly no` —
   2026-11-07 개정. 처음에는 RDB `save 3600 1 300 100 60 10000` + AOF `everysec`였는데 n150에서 사흘에 53 GB를 써
   같은 SATA SSD의 flush 대기로 Map 적재 쓰기가 timeout났다. Map ADR-114가 "RDB만으로 충분"이라 했고, 정상 종료는
   마지막 스냅샷을 쓰므로 15분은 비정상 종료 때 잃는 최대 범위이며 그동안은 직전 세대를 그대로 내고 다음 schedule run이
   다시 채운다. 지난 `appendonlydir`은 적용 확인 뒤 지운다 — 남겨 두면 나중에 AOF를 다시 켜고 재시작할 때 옛 AOF가
   새 RDB보다 먼저 읽힌다). 같은 개정으로
   Map Dagster code-server(쓰는 쪽)만 `KOR_TRAVEL_MAP_VALKEY_SOCKET_TIMEOUT_SECONDS=10`을 받는다 — Map API(읽는 쪽)는
   기본 2초로 곧바로 503을 낸다. 데이터는 project 범위 internal named volume `kor-travel-map-valkey-data`(MOIS 원천과 같은
   규칙 — `name`·`external` 없음, 격리 스택은 자기 volume을 갖는다)에 둔다. host bind로 두지 않은 이유: C6c 후보 검증은
   **모든** 서비스의 bind source가 이미 있어야 통과하므로, bind로 두면 운영자가 디렉터리를 만들기 전까지 n150의 모든
   C6c 경유 변경(재구축 포함)이 실패한다. n150은 디스크가 하나라 Docker data root가 곧 데이터 디스크다(Valkey를
   eMMC·NVMe가 나뉜 호스트로 옮기면 다시 본다). `stop_grace_period: 60s`로 마지막 RDB 저장을 기다린다.
4. **프로세스.** 이미지 entrypoint(`docker-entrypoint.sh` — `/data` chown, `setpriv`로 uid 999)를 그대로 거친다. 이미지
   PID 1이던 tini 대신 `init: true`, healthcheck는 exec 형식 `valkey-cli -e -h 127.0.0.1 -p 12704 ping`(ADR-52). `-e`가
   없으면 `valkey-cli`는 NOAUTH·LOADING 오류 응답에도 0으로 끝난다(2026-10-23 n150 실측).
5. **순서.** Map API와 code-server는 공용 PostgreSQL과 같은 모양으로 `depends_on: {kor-travel-map-valkey: service_healthy}`다.
   `ensure map`은 의존 폐포로 Valkey를 먼저 올린다. pinned 재구축·같은 pair 수렴은 slot을 `up --no-deps`로 띄워 의존성을
   끌어오지 않으므로, Map·PinVi target의 `runtime_services` 가운데 slot·companion이 아닌 서비스(오늘은 Valkey 하나 —
   `runtime_topology.derive_pinned_infrastructure`가 targets에서 파생, 이름을 외우지 않는다)를 **무엇이든 멈추기 전에**
   `up -d --no-deps --wait`로 올린다. 자리는 같은 pair 수렴 직전, 그리고 전체 경로의 읽기 전용 거부 판정(DB 교체·
   `--restart` R2·S1·격리 전제) **뒤**·`deploy-status.json`의 `in_progress` 기록 **앞**이다 — Valkey가 healthy가 되지 못하면 떠 있던 Map·PinVi와 배포 기록을 건드리지 않은 채 재구축이 끝난다(전체 경로의
   실패 정리 `stop`은 그 뒤 `try` 안에만 있다). 공용 PostgreSQL과 다른 점은 이것이 그 target의 소유라는 것뿐이다 —
   재구축은 Valkey를 멈추지 않는다. n150은 `rehearsal/rebuildable`이라 일반 `ensure`가 거부되므로 첫 기동은 다음
   재구축(또는 같은 pair 수렴)이 한다.
6. **백업 없음.** `ktdctl db-backup`·standalone backup 어디에도 넣지 않는다. 잃으면 Map 적재 job이 다시 채운다.
   `rebuild-pinned --restart`(세 DB를 새로 만든다)도 Valkey는 비우지 않는다 — 원천에서 받은 현재·예보 상태라 Map DB와
   맞출 것이 없고, 다음 적재가 세대를 교체한다. 비워야 하면 named volume을 지우고(`docker volume rm
   kor-travel-docker-manager_kor-travel-map-valkey-data`) 다음 재구축이 빈 Valkey를 올리게 한다.
7. **이미지.** `valkey/valkey:9.0-alpine@sha256:187679e3…`(multi-arch index — amd64·arm64가 같은 digest라 호스트별 이미지
   env가 필요 없다).

### 근거

- 공용 PostgreSQL과 같은 접근 모양(loopback + 비밀번호)이라 새 네트워크 모델을 들이지 않는다. Valkey 전용 bridge
  network는 host network인 Map 서비스가 붙을 수 없다.
- docker `secrets:`(파일)로 넘기면 Valkey 컨테이너의 env에서는 빠지지만, Map 쪽은 어차피 URL env로 받으므로(Map의 PG DSN과
  같은 노출 수준) 얻는 것이 작고 기동 스크립트·healthcheck가 파일을 읽어야 해 복잡해진다(ADR-50).
- 새 검사기·게이트는 더하지 않았다. 재구축에 더한 것은 배포 단계 하나(위 5)이고 대상은 targets에서 파생한다. 결박은 렌더된 모델 테스트 하나(`backend/tests/test_map_valkey_service.py` — 소비자는
  `KOR_TRAVEL_MAP_VALKEY_URL`을 받는 서비스로 파생, URL의 host·port·비밀번호를 Valkey의 `--bind`·`--port`·healthcheck·
  `VALKEYCLI_AUTH`와 대조, 기동 스크립트를 sh로 실제 실행해 거부·stdin 경로 확인)뿐이다.

### 결과(긍정)

- Map ADR-114 3단계(적재 job·REST)가 기댈 저장소가 생긴다. URL env 이름은 Map이 읽을 이름으로 이 PR에서 정한다.

### 결과(부정)

- 새 필수 `.env` 키가 생긴다 — 없으면 Manager의 **모든** compose 명령이 실패한다(설치기가 flip 전에 거부하므로 설치는
  일어나지 않는다). 운영자는 설치 전에 키를 넣는다.
- 비밀번호가 Valkey 컨테이너 env(`VALKEYCLI_AUTH`)와 Map 두 컨테이너 env(URL)에 보인다 — `docker inspect` 권한자에게는
  보인다(Map PG DSN과 같은 수준).
- 운영할 컨테이너가 하나 는다. Valkey가 healthy가 되지 못하면 `ensure map`도, pinned 재구축·수렴도 실패한다(재구축은
  아무것도 멈추기 전에 실패한다 — 떠 있던 Map·PinVi는 그대로다). 비밀번호 문자 규칙은 Valkey 기동에서만 보므로 base64
  비밀번호는 설치는 통과하고 다음 재구축에서 실패한다(값 검사기를 더하지 않았다 — ADR-50; `.env.example`이 hex를 적는다).
- `maxmemory`가 1 GB라 Map이 새 세대를 다 쓴 뒤 옛 세대를 지우는 동안 순간 사용량이 데이터의 두 배가 된다(예상 0.2~0.5 GB면
  여유). 그 위에 RDB fork의 copy-on-write가 얹혀 `mem_limit` 1536m에 다가갈 수 있다 — Map ADR-114 3단계 키
  설계가 세대 크기를 이 안에 둔다.

### 후속

- (open) Map ADR-114 3단계에서 Map이 `KOR_TRAVEL_MAP_VALKEY_URL`을 읽는다. 이름이 바뀌면 이 앵커를 같이 고친다.
- (open) M05 격리 스택(bridge network)은 Valkey를 아직 싣지 않는다 — Map이 Valkey 없이 기동 실패하게 되면(ADR-114 §4는
  해당 엔드포인트만 503) 그때 격리 스택에 더한다.


## ADR-60: 서비스의 현재 이미지는 단일 current 표식과 ID overlay로 기록한다

- 상태: accepted (설계·초기 등록 CLI, 운영 이관은 별도)
- 날짜: 2026-10-28
- 결정자: 이슈 #568 해결을 요청한 사용자 범위에서 Codex

서로 다른 배포기가 base Compose·overlay·staged marker를 섞어 재생성 시 옛 이미지로 돌아갈 수 있었다.
서비스별 절대 current symlink와 완성된 immutable images.yml/manifest.json을 정본으로 정한다.
기존 host G를 보존하고 current는 health 관측 뒤 마지막에 바꾼다. 새 receipt/permit 체인은 도입하지 않는다.
source revision은 구성요소별 관측값이며 혼합·미확정의 공통 revision은 null이다.
DB migration 뒤 자동 이미지 rollback 및 pointer 선행 rollback은 채택하지 않는다(ADR-51).

D1–D8 결정·파일/권한·CLI·실패 모드·단계별 미완 범위는 [서비스 현재 릴리스 표식](service-current-release.md)을 따른다.
초기 adopt는 runtime을 바꾸지 않는다. 기존 배포기 wrapper 이관과 base 기본값 제거는 별도이며,
그 전에는 raw Compose 우회를 차단했다고 주장하지 않는다.

### 2026-11-12 후속: UI 후보의 명시 적용

기존 recreate/adopt는 그대로 두고 별도 apply-candidate CLI/SDK를 추가한다. catalog의 UI 단일
그룹에 한해 승인된 merged source SHA와 immutable image ID/OCI source를 검증하고 기존 G와
frozen stdin 실행을 재사용한다. health·비선택 identity/config·pointer race 검사 뒤 D1~D5의
동일 manifest/overlay/current를 발행한다. 새로운 receipt·잠금·서명 계층을 만들지 않는다.

paired 배포 기록과 pair pin은 읽기 전용 기준선으로 유지한다. 새 UI SHA로 API/Dagster의
map_revision을 바꾸지 않으며 최신 UI의 authority는 component current다. 실패 시 current는
이전 값을 유지하지만 UI runtime mutation은 이미 적용됐을 수 있고 자동 rollback을 보장하지 않는다.
운영 수용은 별도 delta 리뷰2건·CI·머지·정식 trusted upgrade 뒤에 진행한다.

## ADR-61: 컨테이너 로그 상한은 Manager compose의 `x-logging` 한 자리에 둔다

- 상태: accepted
- 날짜: 2026-11-03
- 결정자: 소유자(위치 선택) · Claude(구현)

### 컨텍스트
읽기 전용 감사에서 n150·odroid의 운영 컨테이너가 모두 `json-file` driver를 `max-size`·`max-file` 없이 쓰고, 두 호스트
모두 `daemon.json`에 기본값이 없었다. 로그는 컨테이너가 지워질 때까지 자란다(n150 공용 Dagster daemon 887 MB).

### 결정
상한은 `daemon.json`이 아니라 `docker-compose.yml`의 `x-logging`(`json-file`, 50m × 5) 한 자리에 두고, restart 정책이
`unless-stopped`인 서비스 전부가 alias로 받는다. 값은 env로 열지 않는다.

### 근거
- `daemon.json`은 Docker 재시작(호스트의 모든 컨테이너)이 필요하다. compose는 서비스마다 다음 재생성 때 적용된다.
- env 재정의는 쓰는 곳이 없다 — 공용 PostgreSQL 튜닝에서 쓰이지 않는 `${…:-}` 우회로를 걷어낸 것과 같은 판단이다
  (Simplicity First, ADR-50).
- 서비스 이름을 외우지 않는다: `backend/tests/test_compose_log_limits.py`가 원문 파싱과 실제 `docker compose config`
  렌더(모든 profile) 두 층에서 restart 정책으로 상시 서비스를 파생해 상한과 단일 정책을 단언한다.

### 결과(긍정)
- 상시 서비스 하나의 로그가 **다시 만들어진 뒤** 최대 250 MB로 묶인다. 새 상시 서비스(`on-failure`·`deploy.restart_policy`
  포함)가 상한 없이 들어오면 테스트가 빨갛다.

### 결과(부정)
- 공용 PostgreSQL 허용 목록(`_POSTGRES_ALLOWED_SERVICE_KEYS`)에 `logging`을 더했다. 원격 driver가 서버 출력을 호스트 밖으로
  보내지 못하게 PostgreSQL의 driver는 `json-file`만 받는다(없거나 모양이 다르면 거부) — 다른 driver가 필요하면 그 검사를
  명시적으로 넓혀야 한다(새 실패 모드). 이 driver 검사는 PostgreSQL에만 있다 — 다른 서비스의 driver는 종전처럼 C6c가 보지
  않는다(ADR-50, 넓히지 않는다). `logging: {driver: json-file}`만 있고 options가 없으면 C6c는 통과한다(상한은 보안 경계가
  아니다 — 그것은 위 테스트가 본다).
- 상시 서비스 전부의 config hash가 바뀐다. 같은 pair 수렴도 한 번은 Map·PinVi runtime과 Valkey를 다시 만들고, 다음
  cutover/rollback 창은 공용 plane daemon·webserver를 부수 효과로 다시 만든다. production에서 `ensure`는 거부되므로 공용
  PostgreSQL을 다시 만드는 Manager 경로는 없다 — 계획 창의 손 명령이다. 경로별 효과와 경로가 없는 컨테이너 목록은
  `docs/prod-deployment.md` §11.
- 공용 Dagster plane의 drift 판정이 render의 `logging`과 컨테이너 `HostConfig.LogConfig`를 대조한다(2026-11-03 소유자
  결정) — 설치 뒤 첫 재구축·`dagster-plane converge`가 webserver·daemon을 한 번 다시 만든다(서비스마다 1~2분 중단, 진행 중
  run은 끊기지 않는다). render가 `logging`을 말하지 않으면 보지 않는다. gateway는 그 경로 밖이다.
- odroid의 컨테이너는 이 compose가 아니라 저장소 밖 compose(`kor-travel-odroid` project)와 transport 저장소 compose로 돈다 —
  이 결정만으로는 odroid에 상한이 생기지 않는다.

### 후속
- (open) 공용 PostgreSQL을 계획 창에서 다시 만든다(shared-postgres-onboarding §6.1 C9).
- (done 2026-11-03) plane drift 판정이 `HostConfig.LogConfig`를 본다 — 소유자 결정, `_plane_log_config_drift`.
- (open) 공용 Dagster gateway의 재생성 창(plane drift 경로 밖).
- (open) rustfs·prometheus·grafana·cadvisor·Concierge(activate-concierge 전)의 재생성 창.
- (open) odroid `/opt/kor-travel-odroid/compose.yml`·`compose-mon.yml`(T-OPS-01b 이관과 함께)과 transport 저장소 compose에 같은 정의.


### ADR-60 후속 — 기존 component 그룹의 UI 선택

Geo/Weather의 UI 단독 후보는 targets의 등록된 UI 역할을 기존 main current 안에서 선택한다.
새 group을 중복 등록하거나 paired pin을 다른 앱에 확장하지 않는다. Map의 기존 paired 후보
조건은 보존하고 Docker 단일 UI 실행·관측·current 발행 코드를 공유한다. 별도 봉인·digest·phase
gate는 만들지 않는다. 적용 절차와 실패 후 실제 상태 구분은 [현재 release](service-current-release.md)의
기존 혼합 그룹 UI 절을 따른다. 이 문서는 구현 결정이며 운영 수용 완료를 주장하지 않는다.


component UI의 승인 환경은 G 안에서 읽은 현재 effective 값이다. 저장된 Compose 선언이 옛
설정일 때 이를 새 UI에 되돌리지 않는다. 현재 값을 우선하고 후보 이미지의 추가 기본값만 합친
한 번의 stdin을 사용하며 선택 env_file을 다시 읽지 않는다. 실행 전후와 발행 직전에도 같은
환경/이미지 관계를 대조하고 비밀은 render 전부터 가린다. 영구 env 해시나 새 상태 schema는
추가하지 않고 기존 terminal 진단을 사용한다. 기존 Map paired 경로의 환경 의미는 유지한다.

raw Docker 환경값은 component bind 경계에서 Compose literal 표현으로 한 번 변환한다. 승인·사후 비교는 raw 값을 유지하고 이미 정규화된 Compose용 Map 공통 escaper는 변경하지 않는다.


## ADR-62: Transport core는 정상 이미지와 local state를 별도 증명해 인계한다

- 상태: implemented — 소스 검증·독립 검토 단계, 운영 적용 전
- 날짜: 2026-11-13
- 결정자: 사용자 승인 범위의 Codex 구현

### 컨텍스트

Transport의 정상 Git/COPY build는 mutable state를 이미지에 넣지 않는다. 현재 CS의
local artifact/compute log는 `/opt/dagster/state` writable layer에 있어 checkpoint
volume 유지나 기존 prebuilt-v1 receipt 자기 일관성만으로 새 CS의 보존을 증명할 수 없다.

### 결정

기존 UI-only 경로를 넓히지 않고 Transport/core 전용 CLI/factory를 둔다. 기존 G와
같은 project lease를 전 구간 보유하고, 승인된 normal build receipt의 false 플래그는
유지한다. 별도 runtime-v1의 schema/drain/source state를 읽어 검산한 뒤, 이전 state를
private snapshot하고 새 CS를 no-start로 만들어 고정 경로에 복원·readback한 후 시작한다.
같은 정상 ImageID를 유지하며 image commit/retag·mount migration·DB migration을 하지 않는다.

### 공개 client 입력의 보존 경계

기존 public frontend 이미지의 API base URL/port 기본값이 baked client의 승인 기준이다.
후보 기본값·normal build receipt의 완전한 두 public hash·기존 image label을 함께 대조한다.
live ENV override는 client 번들을 다시 쓰지 않으므로 승인 기준을 바꾸지 않으며, 기존
nonrevision ENV는 그대로 보존한다. snapshot 이전과 사후/발행 경계에서 재검사한다.
새 서명·필드·설정 재작성 없이 기존 producer의 두 명시 입력을 사용한다. 누락 증거를
거부하므로 기존 producer를 호출할 때 빈 base URL도 생략하지 않는 것이 필요하다.

### 결과와 한계

기존 current schema와 publisher를 재사용하고 health/보호 조건 성공 뒤에만 current를
교체한다. 실패하면 snapshot/이전 current를 보존하되 실제 runtime 일부는 이미 바뀌었을
수 있다. 자동 복원·재시도는 하지 않는다. generic archive API·별도 서명·permit 체인은
추가하지 않는다. 비협력 root의 별도 writer를 막는 분산 fence는 아니다. 실제 Engine의
no-start/state 인계와 최종 운영 수용은 두 소스 리뷰·정확 CI·병합 및 승인 tuple 후속 gate다.
기능 계약과 실패 처리는 [서비스 현재 릴리스 표식](service-current-release.md)을 따른다.

## ADR-63: 공용 Dagster instance는 `run_retries`만 더하고 job tag 값별 한도는 두지 않는다(T-486b 안 (가))

- 상태: accepted — 소스 구현, 운영 적용 전(적용 일정은 소유자)
- 날짜: 2026-11-17
- 결정자: 소유자(안 (가) 선택), 구현은 Claude

### 컨텍스트

Common [T-486b](https://github.com/digitie/kor-travel-common/blob/main/docs/tasks/T-486b-ktdm-shared-dagster-per-job-limit.md)는
공용 `config/dagster-shared/dagster.yaml`의 concierge `kortravelcommon/job` 리터럴 한도 다섯을 값별 한도 1
(`applyLimitPerUniqueValue`) 일반 규칙 하나로 바꾸고 `run_retries` 블록을 더하자고 권고했다. 공통 가이드
([dagster-adoption](https://github.com/digitie/kor-travel-common/blob/main/docs/runbooks/dagster-adoption.md) §3)는
"`kortravelcommon/job` 값별 동시성 1"을 daemon 소유 저장소에 두라고 한다.

2026-11-17 운영 공용 webserver의 읽기 전용 GraphQL 실측(최근 30일 41,116 run, 정본은 위 task 파일의 "영향 자료와 결정"):

- map: 같은 job tag 값이 동시에 여럿 도는 경로가 있다. queue sensor가 15초 tick마다 run_key가 다른 worker run을
  내며 모두 같은 값 `map/feature_update_request_worker`이고, instance가 `kor_travel_map.feature_update_request_id`
  key로 의도적으로 동시 4를 허용한다(실측 동시 실행 2, 동시 존재 11). 관리자 수동 실행·schedule·geo 릴리스 sensor도
  적재 job을 겹치게 할 수 있다(`mois_licenses`·`visitkorea_festivals` 2).
- pinvi: 같은 값 동시 실행 1. concierge: 리터럴 다섯으로 이미 1. weather·transport·geo: 공용 n150에 run 없음.
- 재시도: `dagster/retry_number` tag가 붙은 run은 없었다. `dagster/max_retries`는 map·concierge 0,
  pinvi 0 또는 1(멱등 job 다섯).

값별 한도 1을 일반 규칙으로 두면 map worker의 동시 실행이 설계값 4에서 1로 줄고 적재 job이 직렬화된다. 이는
task의 차단 조건("map의 동시 run이 한도에 걸려 줄어드는 것이 확인되면 일반 규칙을 채택하지 않는다")에 걸린다.
Dagster의 tag 한도는 code location 범위를 받지 않으므로 "map만 빼고"(안 (나))는 그대로 표현할 수 없다.

### 결정

소유자가 안 (가)를 골랐다. concierge 리터럴 다섯은 그대로 두고, job tag 값별 한도 규칙은 더하지 않으며,
`run_retries: {enabled: true, max_retries: 0, retry_on_asset_or_op_failure: false}`만 더한다. 값은
pinvi·weather·transport standalone instance 사본과 같다(Dagster 1.13.24).

### 근거

- 기본 횟수 0이므로 run에 `dagster/max_retries`(1 이상) tag를 단 job만 자동 재실행된다. 오늘은 pinvi의 멱등 job
  다섯뿐이다. map·concierge는 0을 달아 동작이 바뀌지 않는다. op·asset 실패는 재시도하지 않아 provider 재시도와 다음
  정상 schedule이 그 몫을 계속 갖는다.
- 일반 규칙을 피해 map의 의도된 동시성(4)을 지킨다. Manager는 서비스별 분기를 새로 더하지 않는다 — 기존
  리터럴만 남고 새 블록은 instance 전역 값이다.

### 공통 가이드와의 차이

- 공용 instance에는 `kortravelcommon/job` 값별 동시성 1 일반 규칙이 없다. concierge만 다섯 값을 리터럴로 1로
  묶는다. pinvi는 자기 schedule만으로 같은 값이 겹치지 않고(실측 1), map은 의도적으로 같은 값을 4까지 겹친다.
- 그 밖의 tenant가 같은 값의 동시 1을 원하면 리터럴 항목을 더하거나, 자기 run에 요청마다 다른 job tag 값을 단 뒤
  (안 (다)) 일반 규칙을 다시 검토한다.

### 결과(긍정)

- pinvi 멱등 job 다섯이 standalone 때처럼 worker·launcher 장애에서 1회 복구된다.
- 렌더러(`shared_dagster_instance.py`)는 바꾸지 않았다. 정수 한 자리 파생과 호스트 override 재직렬화 모두 문서
  전체를 보존한다. 시험이 그 두 경로에서 `run_retries`와 override 밖 tag 한도가 기본 그대로인지 본다.

### 결과(부정)

- instance 파일 digest가 바뀐다(compose 기본 digest 함께 갱신). 효과는 daemon이 새 파일로 다시 만들어질 때부터다.
  설치만으로는 떠 있는 plane이 바뀌지 않는다.
- pinvi의 운영 동작이 바뀐다(위 다섯 job의 재실행). 되돌리려면 이 블록을 지우거나 pinvi tag를 0으로 바꾼다.

### 후속

- (open) 운영 적용: Manager 설치 뒤 `ktdctl dagster-plane converge --dry-run`/`--confirm`(소유자 일정).
- (open) 적용 뒤 관찰: `dagster/retry_number` tag가 붙은 run이 pinvi 다섯 job 밖에서 생기지 않는지.

## ADR-64: 공용 Dagster plane 수집 감시는 Manager backend가 Dagster 밖에서 돌린다

- 상태: accepted — 소스 구현, 운영 설치 전(n150은 부모, odroid는 Codex)
- 날짜: 2026-11-24
- 결정자: 소유자 지시(수집 실패 감사 §4 #1·#3·#19 전부 진행), 구현은 Claude

### 컨텍스트

2026-11-23 수집 실패 감사(Map `docs/reports/2026-11-23-collection-failure-audit.md`)는 두 plane 모두 경보가 없어
PinVi(11-13~16)·concierge(11-14~18) run 전부 실패, odroid 특보 이벤트 11-18부터 100% 실패를 아무도 몰랐다고 적었다.
n150 사건은 code-server의 `dagster api grpc` 프로세스가 fd를 다 써 55·100시간 동안 launch·sensor가 실패한 것이었고
컨테이너 healthcheck는 healthy였다. odroid weather location은 11-19 17:15~20:20 기록 없이 멈췄고 원인을 볼 스택이 없었다.
Manager에는 기존 알림 발송 수단이 없다(Alertmanager는 두지 않는다 — ADR-58 결정 11, Resend 이메일은 보류 #720).

### 결정

Manager backend(systemd `ktdm-backend`)의 백그라운드 루프가 자기 호스트 plane의 Dagster storage(`dagster_shared`)를
`docker exec … psql` 읽기 전용 트랜잭션으로 질의하고 호스트(디스크·PSI·Dagster 프로세스 fd)를 읽어 경보를 판정한다.
임계값은 `config/plane-watchdog.yml`, 결과는 대시보드 "수집 경보" 패널·`GET /api/v1/plane-alerts`·로그·`/metrics`로 낸다.
외부 발송은 일반 webhook 하나를 기본 꺼짐으로 둔다. location 정지 때 daemon·code-server 스레드 상태(py-spy가 있으면 Python
스택)를 파일로 남긴다. 자세히는 [plane-watchdog.md](plane-watchdog.md).

### 근거

- Dagster sensor로 만들면 감시 대상이 멈출 때 감시도 멈춘다. Manager backend는 plane과 독립이고 이미 root로 Docker·`/proc`에
  닿으며 백그라운드 루프(metrics collector)를 갖고 있다 — 새 프로세스·timer를 더하지 않는다.
- storage 접근은 백업 primitive와 같은 경로(local socket, `POSTGRES_USER`)라 새 비밀·role이 없다. 공용 PG가 loopback 전용이라
  각 호스트가 자기 plane만 본다.

### 결과(긍정)

- 감사의 세 사건(특보 100% 실패, weather location 정지, PinVi launch·sensor 연속 실패)이 실물 fixture로 결박된 시간 안에 울린다.
- fd를 프로세스별로 지표화해(`ktdm_dagster_container_open_fds` 등) 누수를 Prometheus에서 추적한다.

### 결과(부정)·잃는 것

- ~~외부로 아무도 깨우지 않는다.~~ 2026-11-24 Telegram 발송(위험 즉시·주의 하루 1회 요약) — plane-watchdog.md §7.
- 모든 instigator를 사람이 끈 location은 lookback(24시간) 동안 정지 경보가 날 수 있다(DB status를 믿지 않기 때문).
- odroid처럼 CPU가 포화한 호스트에서는 기동 직후 질의가 수십 초 걸린다(statement_timeout 60초 안).
- ~~code-server 자동 재시작은 하지 않는다(제안 문구만).~~ 2026-11-24 소유자 승인으로 좁은 조건에서만 한다(grpc fd ≥90% 또는 launch 연속
  실패, 그 location 실행 중 run 0, 컨테이너당 6시간 1회, n150만, 정식 `control_container` 경로 = C6c host lock 비대기) —
  [plane-watchdog.md §9](plane-watchdog.md#9-code-server-자동-재시작소유자-승인-2026-11-24--제한적).

### 후속

- (open) 두 호스트 설치, py-spy 설치, 발송 채널 결정.

## ADR-65: 공용 Dagster 테넌트 공정성 — location 상한은 호스트 전역보다 작게, `dagster/priority`는 실시간 10·매시 5·배치 0

- 상태: accepted — 소스 반영, 운영 적용 전(n150은 부모, odroid는 Codex)
- 날짜: 2026-11-24
- 결정자: 소유자(값과 규칙), 구현은 Claude

### 컨텍스트

2026-11-23 수집 실패 감사 §1.4·§2.6 9: n150의 location 상한 map·pinvi 10은 전역 6보다 커서 무는 일이 없었다 — Map 적재가 6을
다 차지하면 PinVi·Concierge run이 큐에 남았다. 어느 테넌트도 `dagster/priority`를 달지 않아(transport는 11-24에 먼저 적용) 큐가
찰 때 5분 실시간 수집과 하루 한 번 backfill이 같은 FIFO 줄에 섰다.

### 결정

1. location(`dagster/code_location`) 상한은 그 호스트의 전역 상한보다 작다. n150: Map 4·PinVi 2·Concierge 2(전역 6),
   odroid: transport 3·weather 3·geo 1 그대로(전역 5).
2. `dagster/priority`: 실시간 수집(지금 상황, 1시간 미만 주기) 10, 매시 수집(시간 단위로 바뀌는 값, 1시간 이상·하루 미만) 5,
   배치(기준 자료는 주기와 무관, 하루 이상 주기, backfill·정리 등) 0. 음수·10 초과 금지, job 정의 tags에 단다. 정본은 [dagster-tenant-fairness.md](dagster-tenant-fairness.md), 테넌트 저장소는 링크만 한다.

### 근거

- 상한이 전역보다 크거나 같으면 독점을 막지 못한다. 합이 전역보다 큰 것은 괜찮다 — 예약이 아니라 독점 방지다.
- n150 값은 기본 `dagster.yaml`에 둔다(n150은 override 없이 기본을 쓴다 — `test_committed_odroid_tunings_are_explicit_and_n150_inherits`).
  호스트 override로 n150만 바꾸면 n150도 기본을 쓰지 않게 되고 기본 파일의 Map·PinVi 값이 어느 호스트의 정책도 아니게 된다
  (기본의 geo·weather 10은 n150에 없는 location의 자리표시 값이다 — odroid가 덮어쓴다).
- 우선순위 분류는 자료의 성격과 주기로 한다 — transport가 먼저 쓴 값(실시간 10·유가 5·시간표·기준정보 포함 나머지 0)을 그대로
  설명하는 규칙이라 이미 배포된 테넌트를 거의 바꾸지 않는다(다른 하나 `reference_export_prepare_job` 5는 transport 후속 확인).

### 결과(긍정)

- Map 적재가 몰려도 n150에 2자리가 남는다. 테넌트가 priority를 달면 큐가 찰 때 실시간 run이 먼저 나간다(전역이 이미 가득이면
  정렬 전에 dequeue를 건너뛰므로 슬롯이 빌 때까지는 모두 기다린다).
- Map 관리자 요청 worker 상한을 location 상한보다 작게(4→2) 해 정기·상태 적재 몫을 남긴다.
- 두 호스트 렌더 결과로 규칙을 시험한다(`test_every_location_cap_is_below_its_host_global_budget`).

### 결과(부정)·잃는 것

- Map 전체 적재의 동시 run이 6에서 4로 준다(다른 테넌트가 비어 있을 때도).
- 기본 파일 bytes가 바뀌어 두 호스트 instance digest가 모두 바뀐다(odroid는 n150 location 항목의 값만 바뀌어도 직렬화가 달라진다) —
  각 호스트 plane 재생성이 필요하다. odroid는 #634 수렴과 함께 하면 한 번이다.
- 우선순위는 줄 순서만 바꾼다. 도는 run을 멈추지 않는다.
- pool에 막혀 큐에 남은 run도 location tag 카운터를 쓴다(Dagster 1.13.24) — 도는 Map run과 앞줄 pool 대기 run의 합이 4에 닿으면
  priority 0 Map run(관리자 요청 포함)이 막힌다. n150 수렴은 Map priority PR(state job 10) 배포 뒤로 한다.

### 후속

- (open) PinVi·Concierge·geo의 `dagster/priority` 적용, 대화형 요청 run의 등급.

## ADR-66: 공용 Dagster storage 보존 정리는 Manager가 주 1회 SQL 배치로 한다

- 상태: accepted — 소스 구현, 운영 설치 전(n150은 부모, odroid는 Codex)
- 날짜: 2026-11-24
- 결정자: 소유자(보존 일수·주기·소유), 구현은 Claude

### 컨텍스트

Dagster `retention`은 RUNNING instigator의 tick만 지운다. run·event_log에는 보존 설정이 없고 멈췄거나 workspace에서 빠진
instigator의 tick은 남는다(n150 약 7.1만 행). n150 event_logs 2.0 GB·job_ticks 1.1 GB가 무기한 증가한다(2026-11-23 수집 실패 감사 §1.4).

### 결정

Manager가 두 plane 공통 설정(`config/dagster-storage-retention.yml`)으로 주 1회(일요일 06:10 KST, systemd timer) 정리한다:
종료 run SUCCESS 90일·FAILURE·CANCELED 180일(그 run의 event_logs·run_tags·asset_event_tags·asset_check_executions 포함),
RUNNING이 아니고(14일 안에 갱신된 DECLARED_IN_CODE도 제외) 14일 안에 tick이 없는 instigator의 14일 넘은 tick. 자산 상태·backfill·
concurrency를 쥔 run은 남기고, 재실행 계보(root tag 묶음)는 통째로만 지운다.
배치 트랜잭션·statement/lock timeout·진행 로그·dry-run 기본. 자세히는 [dagster-storage-retention.md](dagster-storage-retention.md).

### 근거

- Dagster `delete_run`과 같은 표들을 지우되 SQL 한 트랜잭션으로 옮겼다 — 배치·timeout을 걸 수 있고, `delete_run`이
  지우는 자산의 최신 event를 남기며, `delete_run`이 남기는 asset_check_executions 고아를 지운다.
- Dagster를 import하지 않으므로 검토한 schema 판(1.13.24, `29b539ebc72a`)에서만 돈다. host 이미지 핀과 시험으로 결박했다.
- 공용 Dagster 밖(systemd)이라 plane이 멈춰도 돈다. storage 접근은 백업·수집 감시와 같은 길이라 새 비밀·role이 없다.

### 결과(긍정)

- 첫 실행이 n150 tick 약 7.1만 행·odroid 326행을 지운다. run 삭제는 n150 2026-12-29·odroid 2027-01-12 무렵부터 주 1만·5천 run 안팎.
- 실제 Dagster storage 시험으로 고아 0과 정리 뒤 Dagster 읽기를 결박했다.

### 결과(부정)·잃는 것

- 90일(실패 180일) 넘은 run의 로그·event를 UI에서 볼 수 없다. compute log 파일은 이 job이 아니라 code-server별 정리가 맡는다.
- 파일 크기는 줄지 않는다(행 자리 재사용). Dagster를 올리면 이 job은 재검토 전까지 멈춘다(의도).
- 계보 묶음은 통째로만 지우므로, 한 run이 오래 보호되면(자산 최신 event 등) 그 묶음의 다른 run도 함께 남는다.
- 정리 시작 뒤 90일 넘은 run을 재실행하면 새 자식은 판정 snapshot에 없어 조상이 지워질 수 있다(받아들인 경합).

### 후속

- (open) 두 호스트 설치·timer 활성, 첫 실행 결과 기록. 수집 감시가 timer 실패를 보게 할지.
- (2026-12-12 정정 — **소유자 결정**) 보존 일수를 SUCCESS 90→30일, FAILURE·CANCELED 180→90일로 줄인다(소유자 승인 2026-12-12).
  설정은 두 plane 공통이라 **n150과 odroid 모두**에 적용된다(각 호스트의 다음 Manager 설치 뒤 첫 일요일 timer). 근거: Dagster 태그·커서
  조회 비용이 그 태그를 단 run 수에 비례한다(n150 Map 1.8만 run, 평균 116 ms — 계획기가 1,435행으로 오추정해 커서로 좁히지 못한다).
  30일 정상 상태 Map run 약 1.05만이면 블록 약 −42%, 90일 정상 상태면 약 +74%. 같은 정정으로 보호를 하나 더한다 — **job별(repository별)
  최신 SUCCESS run은 나이와 무관하게 남긴다**(창이 월 1회 job 주기보다 짧아져 plane watchdog `schedule_no_success`가 한 번의 실패로
  critical을 내던 것을 막는다, 적대 리뷰 재현). 첫 실행 예상: n150 SUCCESS 약 5~6만 run, odroid 14,321 run(event_log 약 35만 행);
  FAILURE·CANCELED는 두 호스트 모두 아직 90일 넘은 것이 없다. 근거·테넌트 후속은 [dagster-storage-retention.md](dagster-storage-retention.md) §6.

## ADR-67: 운영 박스는 공용 Dagster host 이미지를 빌드하지 않는다 — WSL에서 빌드해 tar로 옮기고 plane 수렴은 받은 이미지만 쓴다

- 상태: accepted — 소스 구현, 운영 설치 전(n150은 부모, odroid는 Codex)
- 날짜: 2026-11-24
- 결정자: 소유자(운영 박스 빌드 금지), 구현은 Claude

### 컨텍스트

`kor-travel-dagster-host:<내용 해시>`는 레지스트리 없이 호스트마다 있는 이미지다(ADR-58 결정 9). 설치로 태그가 바뀌면 plane
수렴(pinned 재구축 안·`ktdctl dagster-plane converge`)이 `up`/`run`에 `--build`를 붙여 **운영 박스에서** 빌드했다. n150은 디스크
대기가 큰 4코어 박스이고 빌드는 PyPI 접근·수 분의 CPU·IO를 쓴다 — 수집 실패 감사(2026-11-23)의 IO 정체 위에 빌드를 얹는다.
소유자 결정(2026-11-24): 이미지·프런트 빌드는 Windows 개발 장비의 WSL에서만, 운영 박스는 완성된 이미지를 받기만 한다.

### 결정

1. 빌드는 `scripts/dagster_host_image.py build --platform linux/{amd64,arm64}`(개발 장비 WSL)가 한다 — build context 내용 해시가
   compose 태그와 같아야 하고, 이미지에 내용 label `io.kor-travel-docker-manager.dagster-host-content=<태그>`를 붙이며, docker-archive
   tar와 receipt(태그·platform·config digest·layer digest·tar sha256)를 쓴다. 설치된 release root(`/opt/kor-travel-docker-manager`)가
   있는 호스트에서는 거부한다.
2. 운반은 `... load --ssh <host> <tar>` — tar sha256을 receipt와 대조하고 받는 쪽 arch가 tar의 platform인지 본 뒤(다르면 load 전에
   거부 — 맞던 이미지를 같은 태그로 덮지 않게) `ssh <host> docker load`, 받은 쪽의 platform·내용 label·
   layer digest가 receipt와 같아야 성공이다. 컨테이너는 건드리지 않는다. 예전에 개발 장비 이미지를 `docker save | ssh docker load`로
   옮긴 방식(journal-archive-02)을 검증과 함께 정식화한 것이다. ghcr push/pull은 쓰지 않는다(레지스트리 없음 — ADR-58 결정 9).
3. plane 수렴은 빌드하지 않는다. `run`·`up` 전에 render의 이미지 전부(plane과 storage migrate one-shot)가 이 호스트에 있고 내용 label이
   태그와 같고 arch가 Docker 데몬 arch와 같아야 한다. 같은 자리에서 render env 가운데 Common wrapper가 거절할 값(빈 값·범위 밖
   pool env·pre-ping·reload)도 거부한다. `up`에는 `--no-build`를 싣는다. pinned 재구축은 slot을 멈추고 올린 **뒤에** plane을
   수렴하므로, plane을 다시 만들 것이면 같은 검사를 **무엇도 멈추거나 `in_progress`를 쓰기 전에** 한 번 더 한다(적대 리뷰 — 늦은
   거부는 Map·PinVi를 내린 채 끝낸다). `converge --dry-run`은 재생성할 것일 때 서비스마다 `ready`/거부 사유를 `images`에 싣는다.

### 근거

- 대조에 image ID를 쓰지 않는다 — n150(containerd snapshotter)은 manifest digest, odroid(overlay2)는 config digest라 같은 tar도
  ID가 다르다. layer diff_id 목록은 저장소와 무관하므로 운반 대조는 그것으로 한다.
- 내용 label은 위조 방지가 아니라 경로 확인이다 — 옛 경로(운영 박스 compose build)로 만든 같은 태그나 손으로 붙인 태그를 거른다.
  태그 자체가 build context 내용 해시라 내용 대조는 태그가, 경로 대조는 label이 한다.
- 스크립트는 표준 라이브러리만 쓴다 — 설치본 venv 없이 저장소 체크아웃에서 돈다.

### 결과(긍정)

- 운영 박스의 plane 수렴이 PyPI·CPU·IO를 쓰지 않는다. 받은 이미지가 맞지 않으면 converge·재구축 모두 무엇도 바꾸기 전에 멈춘다.
- arm64(odroid) 이미지도 같은 스크립트로 WSL에서 교차 빌드한다(qemu binfmt).

### 결과(부정)·잃는 것

- host 이미지가 바뀌는 설치는 운반 단계가 하나 는다. 운반 전 converge는 거부된다(의도).
- label이 없는 기존 이미지(운영 박스에서 빌드한 `0a02ea5b…`·`11a71574…`)는 plane을 다시 만들 일이 생기면 쓰지 않는다 — 이 결정과
  함께 태그가 바뀌므로(Common py 0.1.0.dev2) 두 호스트 모두 새 이미지를 받는다.
- `ktdctl ensure dagster --build`(개발 환경 경로)는 그대로 둔다 — 운영 박스에서 쓰지 않는 것은 문서 규칙이다.

### 후속

- (open) n150·odroid에 `fc52552976c61b10` 운반·converge(n150 부모, odroid Codex).
- (open) 다른 Manager 소유 이미지(compose `build:`가 있는 서비스)도 같은 운반 경로로 옮길지.
- (done 2026-11-25) Manager frontend(systemd `ktdm-frontend`)도 같은 원칙이다 — WSL Docker `node:26.13.1`에서 운영
  `.env.production`으로 `next build`한 디렉터리를 tar·sha256 manifest 대조로 옮겨 교체한다. 2026-11-25 n150 배포가 이 절차였고
  `prod-deployment.md` §4·`common-ui-deployment.md`의 운영 호스트 `npm run build` 안내를 고쳤다.

## ADR-68: 공용 Dagster role 연결 한도는 설정 키(기본 60)이고 수집 경보가 그 비율을 본다

- 상태: accepted — 소스 구현, 운영 적용 전(n150 부모, odroid Codex)
- 날짜: 2026-11-25
- 결정자: 소유자(한도 45 → 60, 경보 80%·95%·연속 조건), 구현은 Claude

### 컨텍스트

Common py 0.1.0.dev2 채택(#646)으로 daemon primary 연결 상한이 12에서 24가 되어, 공용 role `kor_travel_dagster_shared_app`의 바쁜 시간
동시 최악이 daemon 24 + webserver 6 + run worker 12 + 임시 start_run 3 ≈ 45로 `CONNECTION LIMIT 45`에 닿았다. 한도는 db-init
(`kor-travel-shared-db-init-dagster`)의 CREATE·ALTER 두 문장에 리터럴로 있어, 손으로 `ALTER ROLE`해도 다음 실행이 45로 되돌렸다. 이
role의 연결 수를 보는 수단도 없었다.

### 결정

1. 한도는 root `.env` `KTDM_DAGSTER_SHARED_ROLE_CONNECTION_LIMIT`(compose 기본 60, 두 plane 공통 기본값 — odroid는 host compose 사본이
   이관될 때까지 그 사본의 값)이고 db-init 환경
   `KOR_TRAVEL_DAGSTER_SHARED_APP_CONNECTION_LIMIT`으로 들어간다. db-init은 양의 정수(앞자리 0·5자리 넘음 거부)가 아니면 기다리기 전에,
   instance의 비-superuser 자리(`max_connections − superuser_reserved_connections − reserved_connections`) 이상이면 role을 바꾸기 전에
   멈춘다. 창 스크립트(`dagster-shared-cutover.sh`)는 그 env의 렌더 값을 읽는다.
2. 수집 경보(ADR-64)에 규칙 `dagster_role_connections`: storage DB owner role의 client 연결 수 / `rolconnlimit`이 최근 3회 평가 연속
   80% 이상 주의, 95% 이상 위험(심각도는 그 관측 중 가장 낮은 비율). 해소도 3회 연속 80% 밑일 때만이고, 측정 실패 뒤 다시 모으는
   동안·재시작 직후에는 해소하지 않는다(적대 리뷰가 거짓 해소 → Telegram 360분 억제를 재현). `/metrics`에 role 연결 수·한도·비율과 instance 전체 client 연결
   수·자리.
3. 유한 한도의 합이 자리를 넘는 것(n150: Dagster 60 + Map DB 55 = 115 > 97)은 막지 않고 문서로 경고한다 — 한도는 칸막이이지 예약이
   아니다([daemon-pool-adoption.md](daemon-pool-adoption.md) "공용 instance 여유").

### 근거

- 최악 45는 60의 75%(odroid 43은 72%)로 주의선 밑이다. pool을 3+3으로 줄이는 대안은 dev2가 고친 대기·잠금 문제의 여유를 다시 줄인다.
- n150 실측(2026-11-25): client 36/97, 이 role 13. Dagster가 60을 다 써도 37이 남아 지금의 다른 테넌트 22를 담는다. odroid: 30/97,
  이 role 9, 남는 37이 geo·weather·transport 19를 담는다.
- role 이름을 감시 설정에 다시 적지 않는다 — 감시 질의는 이미 `dagster_shared`에 붙으므로 그 DB의 owner에서 유도한다(AGENTS.md 15 유도).
- 상한 검사는 "자리 이상인 한도는 다른 테넌트를 지키지 못한다"를 막는다. 새로 생기는 실패 모드: 누가 `max_connections`를 한도 이하로
  내리면 db-init(곧 `ensure dagster`)이 멈춘다 — 의도된 fail-closed다.

### 결과(긍정)

- 한도 변경이 PR 없이 root `.env` 한 줄 + db-init 재실행이 된다. 손으로 한 `ALTER ROLE`이 되돌려지는 함정이 문서·설정에 드러난다.
- 한도에 다가가는 것을 run 실패 전에 화면·Telegram·`/metrics`로 본다.

### 결과(부정)·잃는 것

- n150은 유한 한도 합 초과가 커졌다(100 → 115). Dagster와 Map이 동시에 최악이면 instance 자리가 먼저 끝나 한도 없는 PinVi·Concierge도
  접속을 거절당한다. `ktdm_shared_postgres_client_connections`로 본다.
- n150에서 이 값을 live role에 거는 Manager 명령은 없다(`ensure dagster`는 production 거부, plane 수렴은 db-init을 돌리지 않는다) — 설치
  뒤 db-init one-shot을 lock G 아래서 직접 돌린다(무중단).

### 후속

- (open) n150 적용(부모): 설치 → db-init one-shot → `rolconnlimit` 60 확인.
- (open) odroid 적용(Codex): host compose db-init의 리터럴 45를 고친 뒤 같은 one-shot.

## ADR-69: odroid 공용 Dagster 용량 — 전역 5→6, weather location 3→4 (weather export 사전 구성 대기)

- 상태: reverted — 2026-11-28 10:38 KST 운영 적용, 같은 날 실측 뒤 두 값을 5·3으로 되돌림(아래 "되돌림")
- 날짜: 2026-11-28
- 결정자: 소유자(값과 위험 수용), 구현은 Claude

### 컨텍스트

weather A3 export 사전 구성(`weather_export_prebuild_job`, cron `23,38`)은 Map 순회 전에 끝나야 적중한다. weather가 우선순위를
0→10으로 올렸지만(weather PR #312, ADR-65 규칙의 예외 — [dagster-tenant-fairness.md](dagster-tenant-fairness.md) §3) 생성→시작
p75 189초·최대 579초(시뮬레이션)로 남았다. 우선순위는 줄 순서만 바꾸고, weather 3자리가 긴 run(단기예보 1~2시간, slow 외부
sweep, 일별 보존)에 잡히거나 전역 5가 차면 슬롯이 빌 때까지 기다린다(odroid daemon tick 2,205번 중 1,034번 "Maximum is 5",
2026-11-25~26 읽기 전용 실측). 운영 이력 재현 시뮬레이션의 예상 적중: 우선순위 10만 19%, + weather 4면 22%, + weather 4·전역 6이면
29%(시작 지연 p75 42초). 근거는 weather 저장소 `docs/export-prebuilt-pages.md` "결정과 적용"과 `W-EXPORT-PREBUILT-CAPACITY-20261126`.

### 결정

1. odroid `hosts.odroid.dagster_max_concurrent_runs` 5→6, `dagster/code_location=kortravelweather_dagster.definitions` 3→4.
   transport 3·geo 1, weather 업무 상한(`external_weather` 2·`external_weather_slow` 1)은 그대로다. n150과 기본 `dagster.yaml`은
   바꾸지 않는다(n150 digest 무변화).
2. ADR-65 규칙은 그대로 지킨다: 모든 location 상한 < 전역(4 < 6, 3 < 6, 1 < 6), location 안 업무 상한 < 그 location 상한(2·1 < 4).

### 근거

- 두 값을 함께 올려야 29%에 닿는다. weather만 4로 올리면 전역 5에서 weather가 4를 쓸 때 다른 테넌트 몫이 1로 줄고(전에는 2),
  전역 6이면 weather가 몰려도 transport·geo에 2자리가 남는다 — 다른 테넌트 몫은 지금과 같다.
- 기본 파일이 아니라 호스트 override만 바꾸므로 n150 plane은 다시 만들어지지 않는다.

### 결과(부정)·잃는 것

- odroid(4코어, RAM 7.5 GiB)는 실측 동안 load average 21~27이었다. 동시 run이 하나 늘면 CPU·메모리·공용 PG 부하와 외부 provider
  동시 호출이 는다. weather code-server는 run worker까지 한 컨테이너라 메모리 상한 2.5 GB를 최대 4 run이 나눈다(OOM이면 그 컨테이너의
  run이 함께 실패한다). 공용 role 연결의 run worker 몫이 약 10→12다(한도 60, [daemon-pool-adoption.md](daemon-pool-adoption.md)).
  소유자가 이 위험을 알고 승인했다.
- 적용하면 odroid instance digest가 바뀌어 daemon·webserver(그리고 같은 파일을 소비하는 code-server)가 다시 만들어진다.

### 후속

- (open) odroid 적용(소유자): arm64 host 이미지 운반 → Manager 설치(odroid converge 회귀 수정 포함 — #657 설치본은 dry-run부터
  `no local owner`로 거부, journal 2026-11-28) → `dagster-instance-config show --json`(`max_concurrent_runs` 6) → `dagster-plane converge
  --dry-run`/`--confirm`([prod-deployment.md](prod-deployment.md) §8.2).
- (open) 배포 뒤 1~2주 관측: load·swap·OOM kill, provider 429, transport·geo queue 대기, role 연결 수, weather 적중률
  (`W-EXPORT-PREBUILT-ACCEPT-20261126`). 나빠지면 두 값을 되돌리는 PR.

### 되돌림(2026-11-28)

적용(10:38 KST) 뒤 약 2.5시간 odroid를 읽기 전용으로 쟀다(geo `pg_dump` 백업 10:31~11:37 포함, 백업이 끝난 뒤에도 나빠졌다).
적용 전 4시간과 비교한다.

| 항목 | 적용 전 4시간 | 적용 뒤(10:38~13:08) |
| --- | --- | --- |
| weather run 생성→시작 p50 / p75 | 133초 / 239초 | 225초 / 592초 |
| transport run 생성→시작 p50 / p75 | 95초 / 175초 | 131초 / 245초 |
| weather 실패 run | 4 | 7 |
| `weather_export_prebuild_job` | 성공 | 5번 모두 실패(`statement_timeout`) |
| `weather_export_maintenance_job` | — | 2번 실패(`retire:statement_timeout`) |
| 13:08 load average / swap 사용 | — | 23.7·28.1·27.6 / 2.0 GB, geo code-server unhealthy |

슬롯을 늘려도 처리량이 늘지 않고 공용 PostgreSQL·CPU 경합만 커져, 목표였던 사전 구성 run이 오히려 모두 실패했다. 소유자 지시로
`hosts.odroid`를 전역 5·weather 3으로 되돌린다. 사전 구성 대기는 슬롯이 아니라 weather 쪽(비용·실행 시각)에서 다시 다룬다.

되돌림 적용(2026-11-28 16:34 KST, 소유자 `dagster-plane converge --confirm`) 뒤 11-30 08:16까지 읽기 전용으로 쟀다.
daemon·webserver `dagster.yaml`은 max 5·weather 3, daemon 로그는 "Maximum is 5"다.

| 항목 | 상향 중(12:34~16:34) | 되돌림 뒤(11-28 16:34~11-30 08:16) |
| --- | --- | --- |
| weather run 생성→시작 p50 / p75 | 282초 / 1,192초 | 140초 / 361초 |
| transport run 생성→시작 p50 / p75 | 182초 / 345초 | 91초 / 165초 |
| `weather_export_prebuild_job` | — | 76번 중 75번 성공(11-29 13:23 한 번 `statement_timeout`) |
| `weather_export_maintenance_job` | — | 34번 중 28번 성공. 실패 6번은 모두 `retire:statement_timeout`(GC 단계는 매번 정상 삭제) |

transport 대기는 상향 전(95초/175초) 수준으로 돌아왔고, weather p75는 상향 전 239초보다 아직 높다.
정리 run의 `retire:statement_timeout`은 상향 전(11-28 09:55)에도 있었으므로 슬롯 수와 별개인 weather 쪽 과제다.
되돌림 뒤 run 집계는 GraphQL 한 번 조회 상한 1,000건(약 1.6일분)이다.

## ADR-70: weather 경보 규칙은 n150 중앙 Prometheus가 평가하고, 발화는 수집 경보(plane watchdog)가 Telegram으로 보낸다

- 상태: accepted — 소스 구현, 운영 적용 전(n150 `prom` 재생성·Manager 설치, `docs/weather-alerting.md` §5)
- 날짜: 2026-12-03
- 결정자: 소유자 지시(weather 경보가 어디서도 평가·발송되지 않는 공백을 닫는다), 설계·구현은 Claude

### 컨텍스트

weather는 자기 경보 규칙(`deploy/prometheus/alerts.yml` — scrape down, 5xx, provider 실패·형식 변경, partition 창, sync 실패,
recovery 정지, 특보 breaker)을 갖고, ADR-47 때는 Manager compose의 `kor-travel-weather-prometheus`(14104)가 그것을 평가했다.
ADR-58 결정 11은 odroid로 옮긴 뒤 그 Prometheus를 n150이 `/federate`로 읽는다고 계획했다. 실제로는:

- weather는 2026-10-14부터 odroid의 host compose(`kor-travel-odroid` project)로 돌고, 그 compose에 weather Prometheus가 없다
  (14104 리스너 없음, 2026-10-17 실측 — T-MGR-04r). odroid는 Manager compose를 쓰지 않는다.
- n150 중앙 Prometheus(`kor-travel-prometheus`, v2.53)는 weather code-server(12203)만 수집하고 weather API는 수집하지 않으며
  규칙 파일을 하나도 읽지 않는다(`/api/v1/rules` 빈 목록, 2026-12-03 실측). n150에는 weather 체크아웃도 없다.
- Alertmanager는 없다(ADR-58 결정 11 "두지 않는다"). 외부 발송 수단은 수집 경보(ADR-64)의 Telegram(소유자 결정 2026-11-24)뿐이다.

그래서 weather 경보는 평가되지도, 발송되지도 않았다(weather `docs/architecture/observability.md`도 그렇게 적는다).

### 결정

1. **평가는 n150 중앙 Prometheus.** odroid에 weather Prometheus를 다시 두지 않는다. 중앙 Prometheus가 weather API `/metrics`
   (odroid `12201`, bearer token)와 code-server(`12203`)를 직접 수집하고 규칙 디렉터리 `config/prometheus/rules/`를 읽는다.
   ADR-58 결정 11의 `weather-federate` job과 "weather-api는 직접 scrape하지 않는다(bearer 토큰 중복 회피)"를 이것으로 대체한다 —
   토큰을 가진 Prometheus는 이제 하나다.
2. **규칙은 weather 정본의 사본.** `config/prometheus/rules/kor-travel-weather.yml`은 weather `deploy/prometheus/alerts.yml`을
   통째로 옮긴 것이고, 머리에 weather commit을 적는다. **odroid에 배포된 weather release와 같은 commit**으로 맞춘다(아직 배포되지
   않은 metric의 `absent()` 규칙은 거짓으로 울린다). 손으로 고치지 않는다 — 고칠 것은 weather에서 고친다.
3. **job 이름은 registry 파생물로 맞춘다.** weather 규칙이 고르는 `kor-travel-weather-api`·`kor-travel-weather-dagster`가 중앙
   Prometheus의 job 이름이 되도록 registry 컨테이너에 `metrics_job`(job 이름 덮어쓰기)과 `metrics_bearer_secret`(compose secret →
   `authorization.credentials_file`)을 더한다. 파생 규칙(T-MGR-04, B-8)은 그대로이고, 규칙이 고르는 job이 파생 job인지 시험이 본다.
4. **발송은 수집 경보.** Manager backend 수집 경보에 규칙 `prometheus_alerts`를 더한다: 중앙 Prometheus가 도는 호스트(registry 파생)의
   Manager가 `127.0.0.1:<port>/api/v1/alerts`를 읽어 firing 경보마다 경보 하나를 만든다. 심각도는 규칙 소유자의 label —
   `critical_severities`(기본 `[critical]`)면 위험(Telegram 바로), 나머지는 주의(매일 요약). 경보 API를 연속 N회 못 읽으면
   `prometheus_unreachable`(위험). Alertmanager는 여전히 두지 않는다.

### 근거

- odroid는 CPU 포화(load 20대)·메모리 7.5 GiB 호스트이고 ADR-58 결정 11이 "odroid에는 exporter만"으로 정했다. 그 호스트의 compose는
  저장소 밖 손 설정이라 두 번째 Prometheus는 검증·파생 밖에 놓인다. n150 중앙 Prometheus는 이미 odroid exporter를 수집하고
  설정이 커밋된 파생물로 시험된다.
- Alertmanager를 두면 새 컨테이너·포트·설정과 두 번째 Telegram 경로(중복 억제·요약·해소 규칙이 둘)가 생기고, Alertmanager 설정은 env를
  펼치지 않아 chat id·토큰을 파일로 따로 써야 한다. 수집 경보에는 이미 위험 즉시·주의 요약·반복 억제·해소·실패 재시도·상태 파일·
  대시보드 패널이 있다(plane-watchdog.md §7) — 새 규칙 하나로 같은 받는 사람·같은 규칙을 쓴다.
- 규칙을 weather 체크아웃 bind(옛 `kor-travel-weather-prometheus` 방식)로 받을 수 없다 — n150에 체크아웃이 없고, 있어도 배포된 weather와
  어긋난다. 사본 + commit 머리말이 "어느 규칙이 평가되는가"를 Manager release 하나로 고정한다.

### 결과(긍정)

- weather의 sync 실패·형식 변경·partition·recovery 정지 경보가 평가되고 Telegram(위험) 또는 매일 요약(주의)으로 간다. 대시보드 "수집 경보"
  패널에도 보인다.
- 다른 형제 서비스의 규칙도 같은 디렉터리에 사본을 두면 같은 길로 간다.

### 결과(부정)·잃는 것

- 규칙 사본은 weather 배포와 손으로 맞춘다(weather 규칙을 바꾸는 weather PR이 배포되면 Manager PR 하나가 따라온다). 어긋나면 규칙이
  조용히 아무것도 고르지 않거나 `absent()` 규칙이 거짓으로 울린다.
- weather 규칙은 지금 전부 `severity: warning`이라 Telegram에는 매일 요약으로 간다. 예외는 Manager 쪽 `critical_alertnames`
  (수집 단절 `KorTravelWeatherScrapeDown`·`KorTravelWeatherSyncStateUnknown` — 다른 경보를 모두 침묵시키므로 바로 보낸다). 그 밖에 바로
  깨울 경보는 weather가 `severity: critical`로 올리거나 이 목록에 더한다.
- Prometheus 재시작 직후(for-grace-period 10분 + 1분)는 해소를 판정하지 않는다 — 그 사이 실제로 풀린 경보의 해소 통지가 그만큼 늦다.
- code-server job 이름이 바뀌어(`kor-travel-weather-dagster-code-server` → `kor-travel-weather-dagster`) 그 series가 끊긴다.
- 경보 평가·발송이 n150 하나에 기댄다 — n150 Prometheus·Manager가 멈추면 weather 경보도 멈춘다(`prometheus_unreachable`은 Manager가 살아
  있을 때만 운다).
- odroid weather API `/metrics`는 수집마다 DB를 읽는다 — 그래서 그 job만 `metrics_interval: 30s`(weather 자체 Prometheus와 같은 주기)다.
- Telegram chat id(`KTDM_ALERT_TELEGRAM_CHAT_ID` → ADR-73부터 `KT_OPS_TELEGRAM_CHAT_ID`)가 비거나 틀리면 화면에만 남는다 — 소유자가 넣을 값이다.

### 후속

- (open) n150 적용 — **weather `c4af8706`(규칙 사본의 source, #328)이 odroid에서 돈 뒤에만**: `KOR_TRAVEL_WEATHER_METRICS_TOKEN` 값 일치 확인 → Manager 설치 → `prom` 재생성 → targets·rules 확인
  ([weather-alerting.md](weather-alerting.md) §5).
- (done 2026-12-12 — ADR-73으로 대체: `KT_OPS_TELEGRAM_CHAT_ID`, 두 호스트에 있음. 옛 키는 퇴역했고 다시 넣지 않는다) 소유자: chat id.
- (done 2026-12-03) T-MGR-06p: registry weather target의 `kor-travel-weather-prometheus`·reload init step·compose 서비스·
  `config/kor-travel-weather/prometheus.yml`(멈춘 n150 `127.0.0.1:14101`을 긁던 사본)·C6c 특권 예외를 지웠다.
- (done 2026-12-03) #673 리뷰 후속: for-grace-period의 `d`·`w`·`y`(Prometheus `model.Duration`) 읽기, Manager·Prometheus 동시 재시작에서
  `for`가 긴 규칙의 pending을 해소로 읽던 것 — 울리는 경보를 `plane-watchdog/held-alerts.json`으로 넘겨 장부를 다시 채운다, 유예 창의
  점검 상태 "유예 중"(`grace`). 자세히는 [plane-watchdog.md](plane-watchdog.md) §3.4.

## ADR-71: odroid 공용 PostgreSQL WAL — `max_wal_size` 2GB→8GB, `wal_compression` off→lz4

- 상태: accepted(소스·기록), 운영 적용 대기(odroid 호스트 compose — Codex)
- 날짜: 2026-12-11
- 결정자: 소유자(값 승인), 기록은 Claude

### 컨텍스트

odroid 공용 instance(`kor-travel-shared-postgres`, PG 18.6 arm64, 4코어·RAM 7.6 GB·NVMe)를 읽기 전용으로 쟀다(통계 초기화
2026-11-17 뒤 약 24일). WAL 2,296 GiB(약 2.46 TB, 하루 약 95 GiB), checkpoint 2,688번 중 1,070번(40%)이 requested(강제)다. 비율은
WAL 양을 따라 움직인다 — PG 로그로 11-20~12-06은 날마다 약 40~55%(WAL 하루 94~114 GiB), 최근 3일(12-08~10)은 약 20%(81~85 GiB).
timed checkpoint의 write 약 810초는 `checkpoint_completion_target` 0.9가 설계대로 주기에 편 것이다. 설정은 `max_wal_size=2GB`·`checkpoint_timeout=900`·`checkpoint_completion_target=0.9`이고
`wal_compression`은 꺼져 있었다 — ADR-58 결정 8 ⅰ의 odroid 값 `zstd`는 호스트 compose(`/opt/kor-travel-odroid/compose.yml`)에
들어간 적이 없다. 15분 평균 WAL(약 1.0 GiB)이 강제 checkpoint 문턱(2048/1.9 ≈ 1.05 GiB)에 붙어 있다.

### 결정

odroid 공용 PG의 `-c`를 `max_wal_size=8GB`, `wal_compression=lz4`로 한다. `checkpoint_completion_target`(0.9 기본)·`min_wal_size`(80MB
기본)·`checkpoint_timeout`(900)은 그대로 둔다. ADR-58 결정 8 ⅰ의 odroid `wal_compression zstd`를 대체한다. Manager `docker-compose.yml`
기본값(n150: `2GB`·`off`, n150 root `.env`는 이미 `lz4`)은 바꾸지 않는다.

### 근거

- 강제 문턱이 약 4.2 GiB가 되어 15분 평균의 약 4배 — 몰림을 흡수하고 checkpoint가 시간 기준으로 돈다. checkpoint가 줄면 그 뒤
  첫 변경마다 쓰는 full-page image(FPI)가 준다.
- lz4는 FPI만 압축하고 zstd보다 CPU가 싸다 — 이 호스트는 CPU가 이미 포화다(기록된 load 15~27, 2026-12-11 관측 중 271~368). 이미지(PGDG 18.6)는 `--with-lz4`로
  빌드돼 `liblz4`를 링크한다(2026-12-11 `pg_config --configure`·`ldd` 확인).
- `checkpoint_completion_target`은 이미 0.9(PG 14+ 기본), `min_wal_size`는 세그먼트 재활용이 이동 평균으로 이미 남겨 두므로 올릴 이득이
  작다 — 과튜닝을 피한다.

### 결과(긍정)

- 강제 checkpoint 비율이 한 자릿수 %로, FPI와 하루 WAL 바이트(=NVMe 쓰기)가 준다(얼마인지는 적용 뒤 잰다 — 기준선은 적용 직전
  며칠의 PG 로그, 24일 누적이 아니다).

### 결과(부정)

- `pg_wal`이 최대 약 8 GB(soft)까지 큰다(지금 624 MB, `/mnt/media` 여유 186 GB).
- 비정상 종료 뒤 재생할 WAL이 최악 약 8 GiB로 늘어 모든 tenant의 복구가 최악 수 분(추정 1.5~5분, 실측 아님) 늦다(평소 15분 timed
  주기에서는 지금과 비슷하다).
- Manager 백업의 디스크 예약분이 살아있는 값에서 유도되어 3 GiB → 9 GiB, restore rehearsal은 `max_wal_size`를 한 번 더 센다.
- 적용에 공용 PG 재생성이 필요하다 — 전 tenant(geo·weather·transport·공용 Dagster plane) 약 30초 순단.

### 후속

- (open) odroid 적용(Codex, 소유자 승인 창): 호스트 compose 두 자리 수정 → `CHECKPOINT` → `up -d --no-deps kor-travel-shared-postgres`
  (`--dry-run` 먼저). STARTED run 0인 창(geo `full_load_batch` 등 장기 run이 끝난 뒤), 공용 Dagster 큐 변경(#684)과는 다른 창.
  절차·확인·되돌림은 [shared-postgres-onboarding.md](shared-postgres-onboarding.md) §15.
- (open) 적용 24~48시간 뒤 `pg_stat_checkpointer`·`pg_stat_wal` 증가분과 `pg_wal` 크기를 이 ADR "결과"에 적는다.

## ADR-72: n150 공용 PostgreSQL — `effective_cache_size` 4GB, `wal_buffers` 64MB, `jit` off(`pg_stat_statements.max`는 그대로)

- 상태: accepted(소스·기록), 운영 적용 대기(n150 공용 PG 재생성 — 소유자 승인 창, Codex)
- 날짜: 2026-12-12
- 결정자: 기록·제안은 Claude, 적용 창은 소유자. 같은 날 소유자가 함께 승인한 run 보존 30/90일(두 plane)은 ADR-66 정정에 적는다

### 컨텍스트

n150 공용 instance(`kor-travel-shared-postgres`, PG 18, 4코어·RAM 15 GB, 통계 초기화 2026-11-15 뒤 약 27일)를 읽기 전용으로 쟀다.
`effective_cache_size`는 1536MB(compose 기본값 = n150)인데 호스트 page cache는 약 4.5 GB(+ shared_buffers 1 GB), available 9.5 GB다.
`wal_buffers`는 기본(-1 → 16MB)이고 `wal_buffers_full`이 18.5만 번(WAL 117 GB, 기록 2.2억 건)이다. `jit`은 기본 on이고 JIT를 탄 문장
12종(1,206회)이 컴파일에 73초를 썼다. `pg_stat_statements` dealloc 1,649번 — 9,085개 `dagster_shared` 항목 중 8,974개가 호출 1번인
`NOTIFY run_events, '<run_id>_<event id>'`(Dagster event log의 알림; 상수가 정규화되지 않는 utility 문장)다.

### 결정

Manager `docker-compose.yml`(기본값 = n150)의 공용 PG `-c`: `effective_cache_size=${KTDM_PG_EFFECTIVE_CACHE_SIZE:-4GB}`(1536MB에서),
새 `wal_buffers=${KTDM_PG_WAL_BUFFERS:-64MB}`, 새 `jit=${KTDM_PG_JIT:-off}`. C6c PG GUC 허용 목록(B-10)에 두 이름을 더한다.
`pg_stat_statements.max` 10000·`track=all`은 그대로 둔다. odroid 공용 PG는 저장소 밖 호스트 compose라 이 변경이 닿지 않는다.

### 근거

- `effective_cache_size`는 계획기 힌트일 뿐 메모리를 잡지 않는다. 4GB = shared_buffers 1 GB + page cache 중 PG 몫 약 3 GB(다른 테넌트·
  swap 2.9 GB 사용 중이라 page cache 전부를 세지 않는다).
- `wal_buffers` 64MB는 공유 메모리 +48MB다. 로컬 재현은 [shared-postgres-onboarding.md](shared-postgres-onboarding.md) §16.
- JIT는 짧은 OLTP 문장에서 이득이 없고, 비용 문턱이 행 수 추정에 달려 짧은 문장도 탄다(실행 183 ms에 JIT 100 ms, 2.1초에 648 ms).
- `pg_stat_statements.max`를 올려도 NOTIFY 항목이 다시 채운다(호출 1번 항목이 먼저 쫓겨나므로 실제 문장 통계는 대체로 남는다).
  `track_utility=off`는 NOTIFY를 없애지만 Map의 `CALL feature.*` 최상위 통계도 잃어 택하지 않았다.

### 결과

- (긍정) 큰 nested loop·인덱스 반복 조회의 캐시 적중을 덜 비관한다. WAL 버퍼가 차서 backend가 직접 쓰는 일이 준다. JIT 컴파일
  시간이 0이 된다.
- (부정) 적용에 공용 PG 재생성이 필요하다(전 tenant 약 30초 순단). JIT로 이득을 보던 긴 분석 질의가 있다면 느려질 수 있다 — 그 세션에서
  `SET jit = on`으로 되돌린다.

### 후속

- (open) n150 적용(onboarding §16 절차, 소유자 승인 창) 뒤: `wal_buffers_full` 증가분을 적용 전과 **같은 길이·같은 요일 구성의 창**으로
  비교(27일 평균은 기준선이 아니다 — 카운터는 대량 적재 때만 몰려 오른다), JIT 0, 상위 문장 평균.

## ADR-73: 공용 운영 콘솔의 Manager 몫 — registry `ops_console`·읽기 전용 Prometheus 질의 gateway·DB별 `ops_monitor`·공용 운영 Telegram 정본 이름

- 상태: accepted
- 날짜: 2026-12-12
- 결정자: agent(Claude) — 소유자 결정(kor-travel-common ops-console Q1·Q3·Q4) 범위 안의 Manager 구현 선택

### 컨텍스트

kor-travel-common이 다섯 앱(geo·map·transport·weather·pinvi) 공용 운영 콘솔 설계를 accepted로 머지했다(`docs/architecture/ops-console.md`,
common ADR-022·023). 설계 §7.1·§8·§12·§13 P3·§13.1 11·12가 Manager에 다섯 외부 선행을 맡겼다(이 저장소 `platform-topology.md` §11):
① n150 node_exporter ② odroid 앱(geo·weather·transport) → n150 Prometheus 질의 경로 ③ 앱 DB마다 `ops_monitor`(모니터 역할 소유 `SECURITY DEFINER`)
④ 다섯 앱 공용 운영 Telegram bot·그룹 비밀 주입 ⑤ registry 파생 origin·proxy 설정. 제약: 운영 공용 instance는 PostgreSQL 18만, Manager API
서비스 토큰 안은 소유자가 기각(Q3), 브라우저는 앱 API origin의 `{ops}/live`에 직접 붙는다(Q1).

### 결정

1. **registry target의 `ops_console` 블록 하나가 앱 하나의 Manager 몫 사실이다** — `app`·`api_service`·`admin_origin_env`·`database`·
   `runtime_roles`. 앱 API의 compose env `KT_OPS_APP`·`KT_OPS_LIVE_ALLOWED_ORIGINS`(`${<관리자 화면 KTDM_PROD_URL_*>:-}`)·
   `KT_OPS_PROMETHEUS_URL`·`KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID`는 그 **커밋된 파생물**이다(`services/ops_console.py`, 시험이 대조).
   이름은 앱 접두 없이 다섯 앱이 같다 — common `kortravelcommon.ops`가 설정을 한 번만 정의한다. compose 밖에서 도는 앱(transport, Manager
   설치 전 odroid 호스트 compose의 geo·weather)은 `ktdctl ops-console env <target>`가 같은 값을 렌더한다(토큰 값은 내지 않는다).
2. **질의 경로는 n150 중앙 Prometheus 하나 + 읽기 전용 질의 gateway(`kor-travel-prometheus-query-gateway`, nginx, `12107`)다.** gateway는
   `/api/v1/query`·`/api/v1/query_range`(GET·POST)만 넘기고 나머지는 404, 출발지 허용 목록(loopback + 운영 콘솔 앱이 도는 다른 호스트의
   addr — registry 파생 리터럴) 밖은 403, 본문 16 KiB·주소당 초당 20회·upstream 30초. 토큰은 두지 않는다. 앱은 registry `prom.consumer_origin`의
   R1 렌더(R2 소비자 env)로 부른다 — n150의 Map·PinVi는 `127.0.0.1`, odroid의 셋은 n150 addr.
3. **node_exporter는 두 호스트 모두 저장소의 정본 `deploy/host-monitoring/compose-mon.yml`(호스트 측 external project, registry `node`
   target `host: all`)로 돈다.** Manager compose에 넣지 않는 이유(호스트 `/` bind가 C6c bind 경계 예외)는 2026-10-16 판단 그대로다.
4. **`ops_monitor`는 Manager가 `ktdctl ops-monitor provision`으로 앱 DB마다 멱등하게 만들고 `verify`로 본다.** 모니터 역할 `kt_ops_monitor`
   (cluster 전역 하나, NOLOGIN, `pg_read_all_stats` INHERIT 구성원, **구성원 0** 불변 조건), 스키마 `ops_monitor`(모니터 역할 소유, 앱
   runtime 역할 USAGE만), 함수 `contract_version()`·`db_activity()`·`db_locks()`·`db_statements(int)`(모니터 역할 소유·`SECURITY DEFINER`·
   `SET search_path = pg_catalog, pg_temp`, PUBLIC EXECUTE 없음, runtime 역할 EXECUTE만). `pg_stat_statements`는 superuser 소유 스키마
   (`ops_monitor_ext`, 앱 USAGE 없음)에 있을 때만 문장 함수를 만든다. 경로는 컨테이너 안 unix socket(무자격증명) `docker exec psql`이다.
5. **공용 운영 Telegram의 정본 이름은 root `.env`의 `KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID`다.** 다섯 앱 API와 Manager 수집 경보
   (plane watchdog)가 같은 두 키를 읽는다 — 옛 재사용(`PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`·`KTDM_ALERT_TELEGRAM_CHAT_ID`)을 대체한다.

### 근거

- **질의 경로 — 호스트별 Prometheus를 택하지 않았다.** odroid에 Prometheus를 두면 같은 지표 저장소가 둘이 되고(ADR-58 결정 11 "n150 중앙
  Prometheus + exporter만"을 되돌린다), 메모리가 빠듯한 odroid에 TSDB를 하나 더 올리며, 앱은 호스트 지표를 어느 쪽에서 읽을지 갈라야 한다
  (설계 §5.11 "모든 앱이 같은 원천"). 중앙 하나 + 좁은 gateway가 단일 정본이고 단순하다.
- **gateway가 Prometheus(`12102`)를 그대로 여는 것보다 낫다.** `12102`는 UI·`/api/v1/status/*`·`--web.enable-lifecycle`(`/-/quit`)까지 가진다.
  gateway는 고정 PromQL에 필요한 두 경로만 연다(최소 권한·읽기 전용). 토큰을 두지 않은 이유: 지표는 비밀이 아니고 쓰기 경로가 없으며, 두 호스트
  `.env`의 교차 비밀(U-2류 — Manager 간 SSH가 없어 대조할 수 없다)을 하나 더 만드는 비용이 얻는 것보다 크다. 출발지 허용 목록 + 읽기 전용 +
  공개 host 없음이 경계다.
- **모니터 역할 "구성원 0"** — 앱 역할 목록에 기댄 검사는 새로 붙은 역할을 놓친다. 구성원이면 `INHERIT FALSE`여도 `SET ROLE`로
  `pg_read_all_stats`를 얻는다(Map은 API 컨테이너가 alembic을 돌린다). 0이면 누가 붙어도 `verify`가 빨갛고 `provision`이 떼어 낸다.
- **확장 스키마 소유자 검사** — 스키마 소유자는 그 안의 남의 함수도 지울 수 있다. 앱이 소유한 스키마(PG15+ `public` = DB 소유자)에 확장이
  있으면 앱이 `pg_stat_statements()`를 바꿔치기해 모니터 권한으로 실행시킬 수 있다. 옮기면 앱 참조가 깨질 수 있어 옮기지 않고 그 함수만 뺀다.
- **정본 Telegram 이름** — 같은 사실(운영 그룹 하나)을 두 이름(앱용·Manager용)에 두면 갈라진다. PinVi 사용자 알림 bot(`PINVI_TELEGRAM_*`)과
  운영 채널을 이름으로 가른다(나중에 운영 bot을 따로 만들어도 키 하나만 바꾼다).

### 결과(긍정)

- 콘솔의 n150 호스트 PSI·디스크가 `unavailable`이 아니게 된다(설계 §13 P3 수용 기준). odroid 앱이 Prometheus를 고정 PromQL로 읽는다.
- 앱 역할에 `pg_read_all_stats`를 주지 않고도 자기 DB 활동·차단·문장을 본다. 경계는 함수 정의 안에 있고 PG18 실컨테이너 시험이 잠근다.
- 다섯 앱의 운영 env가 registry 한 블록에서 나온다 — 앱을 옮기면(host 플립) Prometheus 주소·gateway 허용 목록이 함께 바뀐다.

### 결과(부정)·잃는 것

- 배포 순서가 생긴다: 두 호스트 root `.env`에 `KT_OPS_TELEGRAM_*`를 먼저 넣지 않고 Manager를 설치하면 수집 경보 Telegram이 꺼진다(경보 패널에
  이유가 보인다 — 조용히 사라지지 않는다).
- `ops_monitor`·`ops_monitor_ext`는 앱 DB 안의 Manager 소유 객체다 — 앱 자체 백업을 비-superuser로 복원하면 두 스키마는 실패한다. 복원
  절차는 두 스키마를 빼고 복원한 뒤 `ktdctl ops-monitor provision`을 다시 돌린다(`docs/ops-console-prerequisites.md` §3.5).
- n150 Prometheus `12102`의 LAN 노출·lifecycle API는 그대로다(이 결정은 새 표면을 좁게 만들 뿐 기존 표면을 닫지 않는다 — 후속).
  → 2026-12-12 후속에서 닫았다(아래 후속 둘째 줄).
- odroid의 geo·weather·transport는 Manager compose 밖에서 돈다 — env는 렌더한 줄을 호스트 compose·형제 배포 env에 붙이는 손 단계다.

### 후속

- (open) n150·odroid 배포(Codex) — `docs/ops-console-prerequisites.md` §5.
- (done 2026-12-12 저장소, 적용은 n150 재생성) `12102`를 `127.0.0.1`로 묶고 `--web.enable-lifecycle`을 뺐다. 실측(읽기 전용): `12102`의
  수립된 연결은 loopback뿐이었고, 공개 host `prometheus.digitie.mywire.org`(OPNsense HAProxy → `192.168.1.14:12102`)가 **인증 없이
  인터넷에서** `/api/v1/*`에 닿았고 command에 `--web.enable-lifecycle`이 있었다(= POST `/-/quit`·`/-/reload`가 열려 있었다). LAN 질의는 gateway `12107`, 사람은 Grafana·SSH 터널. 설정 변경은
  `--force-recreate`(reload는 release symlink 때문에 원래도 옛 경로를 읽었다). registry `prometheus`는 HTTP connection·`prod_url_env`를
  버리고 `metrics_port`를 정본으로 한다(다른 호스트 Manager의 원격 관측이 `unreachable`을 띄우지 않게). **잃는 것**: 공개 Prometheus UI
  링크(대시보드 카드의 공개 URL)와 odroid 대시보드의 n150 Prometheus 원격 HTTP 관측(`remote`로 보인다).
- (open) node_exporter `0.0.0.0:12106` 노출(의도한 절충 — 한 정본 파일·odroid 수집) 축소, Prometheus `--query.timeout`·`--query.max-samples` 실측 조정.
- (open) odroid 호스트 compose-mon.yml을 정본으로 수렴(T-OPS-01b — cAdvisor 회수와 같은 창).

### 보강(2026-12-12): 실시간 채널 ticket 서명 비밀

- 결정 1의 "ticket 비밀은 앱 소유라 Manager env에 없다"를 바꾼다: ticket 발급자(관리자 세션을 가진 BFF 또는 API)와 검증자(WS를 여는 API)가 같은
  32바이트 이상 비밀을 가져야 하고, 두 컨테이너 모두 Manager compose가 만든다 — 같은 값을 두 곳에 손으로 맞추게 두면 갈라진다. registry
  `ops_console`에 `ticket_issuers`·`ticket_verifiers`를 더하고, root `.env`의 앱별 키 `KT_OPS_LIVE_TICKET_SECRET_<APP>` 하나를 그 서비스들에만
  컨테이너 이름 `KT_OPS_LIVE_TICKET_SECRET`(여섯 앱 공통)으로 싣는다. 이 이름은 common이 아니라 **이 플랫폼의 Manager 정본**이다(common ADR-022
  결정 8은 비밀을 앱 소유로 둔다) — 각 앱 채택 PR이 이 이름과 읽는 규칙(쉼표 분리·32바이트·자리표시자 거부)을 따르는 것이 채택 항목이다.
  앱마다 다른 키 — 한 앱 키가 새도 다른 앱 WS는 열리지 않는다.
- concierge(#693)의 root 키 `KOR_TRAVEL_CONCIERGE_OPS_LIVE_TICKET_SECRET`은 정본 `KT_OPS_LIVE_TICKET_SECRET_CONCIERGE`로 옮긴다. 컨테이너에는
  concierge가 새 이름을 읽을 때까지 이행 별칭 `KTC_OPS_LIVE_TICKET_SECRET`(같은 root 값)을 함께 싣고, concierge PR 배포 뒤 지운다.
- `targets validate`가 이 호스트 앱의 값을 본다: 비면 경고(polling), 키 하나라도 32바이트 미만·자리표시자·compose가 넘기는 다른 비밀(다른 앱 것 포함)과
  같음·앱 간 공유면 오류. 값은 출력하지 않는다. 교체·생성 절차는 `docs/ops-console-prerequisites.md` §4.3.

## ADR-74: 공용 PostgreSQL 앱 DB에 소유 역할과 갈린 runtime LOGIN 역할을 Manager가 만든다 — geo·concierge부터, 앱 객체 권한은 앱 migration

- 상태: accepted
- 날짜: 2026-12-12
- 결정자: agent(Claude) — Manager 후속 배치 항목 2(역할 분리), common ADR-022 결정 3·설계 §5.7 "권한 강제"를 강제 가능하게 하는 Manager 몫

### 컨텍스트

common 운영 콘솔의 이벤트 원장(common ADR-022 결정 3, 설계 §5.7)은 "원장 우회는 문서가 아니라 **권한으로** 막는다"를 정확성 조건으로 둔다 — 앱
runtime 역할은 `SECURITY DEFINER` `emit_event` EXECUTE와 SELECT만 받고 원장 표·시퀀스에 직접 쓰지 못해야 "`seq` 순서 = commit 순서"가 선다(우회하면
tailer가 이벤트를 조용히 건너뛴다). 그런데 2026-12-12 읽기 전용 실측(`docs/runtime-db-roles.md` §1)에서 공용 instance의 앱 DB는 **전부 앱 프로세스가
DB 소유 역할 그대로 붙는다**: geo·concierge·weather·transport는 `kor_travel_<app>_app` 하나, pinvi는 `pinvi_application_runtime`이 DB·스키마·표를
모두 소유, Map은 소유 역할을 따로 두지만 같은 LOGIN(`ktm_feature_service`)이 `SET ROLE`로 소유자가 된다(Map ADR-100). 소유자에게 GRANT·REVOKE는
아무것도 막지 못하므로 §5.7의 권한 부여는 오늘 장식이다 — concierge는 이미 원장(`ops_console`)을 만들었고 그 함수 ACL은 자기 자신뿐이다. common
§13.2는 이 상태를 "코드 규칙 + CI grep으로만 지킨다 — 역할 분리는 Manager db-init 변경이 필요한 별도 결정"으로 남겼다.

이 결정은 ADR-50(과결박 금지)과 정면으로 부딪친다: "role 분리·상호 배타 게이트… 를 겹겹이 쌓지 않는다. 단일 scoped 주체(geo 패턴)가 기본형이다."
ADR-46은 같은 이유로 PinVi의 다중 역할 모델(M05)을 geo 패턴으로 접었다.

### 결정

1. **앱 DB마다 LOGIN 역할 하나를 더한다 — `kor_travel_<app>_runtime`**. 소유 역할(`kor_travel_<app>_app`)은 그대로 두고 migration·DDL만 맡는다.
   runtime 역할은 `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`, **어느 역할의 구성원도 아니고 아무것도 소유하지 않으며**,
   앱 DB 하나에 CONNECT(+ geo는 admin 소유 `x_extension` USAGE)만 Manager에게서 받는다.
2. **Manager는 역할·비밀번호까지만 만든다**: 앱별 one-shot `kor-travel-shared-db-init-<app>-runtime`(본문 하나 `x-runtime-role-command`)이 root `.env`
   `KOR_TRAVEL_<APP>_SHARED_RUNTIME_PASSWORD` 값을 운영자가 **stdin으로 파이프**해 멱등하게 맞춘다(재실행 = 회전, 구성원 관계는 떼어 내고, 무엇이든
   소유하면 거부, `ALTER ROLE … PASSWORD` transaction에서 문장 통계·로그를 끈다). compose는 이 비밀번호를 secret·보간 어디로도 참조하지 않는다.
   이 one-shot은 **어느 target에도 속하지 않는 profile 뒤 서비스**라 `ensure`·`up`·설치가 돌리지 않는다 — 운영자가 앱 DB 호스트에서 손으로 한 번 run한다.
3. **앱 객체 권한(원장·표·시퀀스·기본 권한)은 앱 migration이 소유 역할로 준다**(common §13.1 2). Manager는 앱 표를 모르고 같은 GRANT를 나눠 갖지 않는다.
4. registry `ops_console.runtime_roles`에 runtime 역할을 둘째로 더한다(첫째 = 오늘 DSN 사용자). 앱 전환 뒤 첫째를 뺀다.
5. **범위는 geo·concierge**(원장을 채택하는 두 앱). weather·transport·pinvi는 원장 채택 때 같은 one-shot을 하나씩 더한다. Map은 자기 모델(ADR-100)을
   유지한다 — 이 결정은 다른 앱의 역할 모델을 바꾸지 않는다.

### 근거 — ADR-50과의 긴장을 어떻게 푸나

- **ADR-50이 금지한 것은 "같은 것을 여러 겹으로 지키는 층"과 영구 고착을 낳는 게이트다.** 여기서 역할 분리는 겹이 아니라 **유일한 집행 수단**이다:
  common 계약이 정확성 조건을 권한으로 강제하라고 정했고, 소유자가 곧 실행 주체면 PostgreSQL에는 그것을 강제할 다른 방법이 없다(코드 규칙·grep은 동적
  SQL·다른 프로세스(Dagster run worker·MCP)·운영자 psql을 보지 못한다). 위반은 화면에서 이벤트가 조용히 빠지는 모양으로 나타나 진단도 어렵다.
- **ADR-50이 기본형이라 한 "단일 scoped 주체"는 프로세스마다 지켜진다.** 각 프로세스는 여전히 DSN 하나·역할 하나다 — 앱 프로세스는 runtime,
  migration runner는 소유 역할. 바뀌는 것은 "migration과 요청 처리가 같은 주체"라는 결합 하나다.
- **최소형이다.** 겹을 만들지 않았다: NOLOGIN 그룹 역할·실행자 역할·`SET ROLE` 구성원(M05·Map 모양)·상호 배타 게이트·봉인·설치/`ensure` 게이트
  없음. 역할 둘, 구성원 관계 0. 새 검사는 one-shot 안의 거부 셋(비밀번호 형식 · 앱 DB/소유자 · runtime이 무엇이든 소유) — 모두 **그 one-shot만**
  멈추고 다른 명령·배포를 막지 않으며, 셋 다 "분리가 무의미해지는 상태에서 비밀번호를 바꾸지 않는다"를 위한 것이다.
- **`SET ROLE` 모양(Map ADR-100)을 택하지 않았다** — 같은 LOGIN이 소유자가 될 수 있으면 탈취된 세션·버그가 경계를 넘는다(권한 경계가 기본값일 뿐 강제가
  아니다). 또 구성원 관계는 `ops_monitor`의 "구성원 0" 불변 조건(ADR-73)과 같은 이유로 늘 드리프트 대상이다.
- **one-shot을 target 밖에 두고 비밀번호를 stdin으로 받는 이유** — 앱 db-init에 넣으면 `ensure geo`가 새 비밀번호가 없는 호스트에서 멈추고, 최상위
  compose secret으로 받으면 Manager의 compose 변경 검사(`_validate_candidate_external_resource_references`)가 문서 전체의 secret을 풀어 보므로 그 앱 DB가
  없는 호스트에도 키가 있어야 한다(적대 리뷰 #700이 잡았다 — #318 weather token 사고와 같은 모양). 전역 전제를 새로 만들지 않는 것이 ADR-50·onboarding
  §6.5의 규칙이다. stdin이면 키는 그 앱 DB 호스트의 root `.env`에만 있으면 된다. 대가: 자동 수렴이 없다(손 실행, 파이프 한 줄).

### 결과(긍정)

- §5.7 권한이 실제로 집행된다 — runtime 세션은 원장에 `emit_event`로만 쓰고, 직접 INSERT·DELETE·`SET ROLE` 소유자·함수 교체가 42501이다(PG18 실컨테이너 시험).
- 앱 요청 경로가 DDL을 못 한다(실수로 인한 스키마 변경·`DROP`이 권한으로 막힌다).

### 결과(부정)·새 실패 모드·잃는 것

- **새 실패 모드**(자세히 `docs/runtime-db-roles.md` §5): DSN 전환 직후 권한 누락 42501(F1), 다음 migration의 새 객체 권한 누락(F2 — 기본 권한으로
  막음), 소유자 전용 동작(DDL·`TRUNCATE`·`REFRESH MATERIALIZED VIEW` — F3, PG17+ `MAINTAIN`이나 `SECURITY DEFINER` 감싸기), 소유 DSN이 다시 긴 수명
  컨테이너로 새면 경계가 조용히 장식이 된다(F4), 비밀번호 둘의 회전 — one-shot부터 DSN 교체까지 새 연결 실패(F5), one-shot 전 `ops-monitor
  provision/verify` 그 DB 빨강(F6), 다른 instance로 복원할 때 역할 먼저(F7), runtime 세션의 TEMP 표가 있으면 회전이 거부된다(F9).
- **강제하지 않는 것**: 다른 DB의 PUBLIC CONNECT(그 DB db-init 몫 — one-shot은 경고만), 소유자 구성원 드리프트의 상시 감시(one-shot 재실행이 고친다).
- **잃는 것**: "앱 하나 = DSN 하나"의 단순함, 앱 컨테이너 안에서 바로 DDL·데이터 수선을 하던 경로(이제 소유 DSN one-shot), Manager의 자동 수렴(이
  역할은 손 실행 one-shot이다).
- **되돌리기**: 앱 DSN을 소유 역할로 되돌리고 재생성하면 끝이다(역할·권한은 두어도 무해). 역할 삭제는 앱 migration이 그 이름을 참조하지 않게 된 뒤에만
  (`DROP OWNED BY` → `DROP ROLE`).

### 후속

- (open) n150 concierge(Claude)·odroid geo(Codex) 적용 — `docs/runtime-db-roles.md` §7.
- (open) geo·concierge 앱 전환(각 에이전트) — 같은 문서 §6. 전환 7일 뒤 registry에서 소유 역할 제거(Manager PR).
- (open) weather·transport·pinvi는 원장 채택 때 one-shot 추가. Map의 `SET ROLE` 모양은 Map 저장소 결정.
- (open, 곁가지) n150 `pinvi` DB의 PUBLIC CONNECT가 회수되지 않았다(`datacl` NULL) — pinvi db-init과 운영 ACL 대조.
- (open) `ops-monitor verify`에 "runtime 역할이 DB 소유자의 구성원이면 위반" 검사, concierge migration one-shot(소유 DSN만, profile 뒤), 기존 앱
  db-init `ALTER ROLE … PASSWORD`에도 문장 통계·로그 끄기(`docs/runtime-db-roles.md` §9).

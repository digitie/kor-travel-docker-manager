## Transport 두 UI의 기존 current 보존

public UI는 service-release apply-component-ui transport, 관리자는 같은 명령의
--component admin으로 선택한다. 기본 transport-frontend 역할과 추가 components.admin은
기존 core/admin current에서 각각 UI 한 개만 가리킨다. target lifecycle·그룹 layout을
늘리지 않고 backend·code-server·migrate·gateway를 실행하거나 운영 checkout을 후보로
동기화하지 않는다. --dry-run 또는 --confirm, merged source와 immutable image ID가 필요하다.

source 표시용으로 등록한 TRANSPORT_ADMIN_RELEASE_SHA만 승인 source·OCI·후보 이미지 기본
Env가 모두 일치할 때 새 SHA로 바꾼다. 인증·세션·지도·DB 키와 그 외 환경은 보존한다.
공식 G·현재 이미지·비선택 보존·health 뒤 current 발행은
[현재 release 규약](service-current-release.md#기존-혼합-그룹의-등록-ui만-교체)을 따른다.

# Docker 관리 설계

이 문서는 `kor-travel-docker-manager`가 Portainer와 유사한 Docker 관리 경험을 제공하되, Kor Travel/PinVi 개발 및 로컬 운영에 필요한 범위로 제한하는 기준을 정리한다.

---

UI 후보의 비선택 보호 비교는 [현재 release 규약](service-current-release.md)의 Mounts 열거 순서
처리를 따른다. Mounts 내부 값·중복과 다른 ordered 배열의 변경 거부는 유지한다.

## 1. 목표

`kor-travel-docker-manager`는 불특정 다수에게 노출되는 범용 Docker 콘솔이 아니다. 목적은 `pinvi`, `kor-travel-concierge`, `kor-travel-map`, `kor-travel-geo`가 의존하는 공용 Docker 인프라와 앱 컨테이너를 한 곳에서 확인하고 실행하는 것이다.

- 의존 Docker가 꺼져 있으면 UI, API, CLI에서 즉시 실행한다.
- 개발환경에서는 필요한 경우 `docker compose up -d --build`로 빌드 후 실행한다.
- UI에서 상태, 포트, 리소스, 로그, compose 설정, Docker inspect 핵심 정보를 확인한다.
- 컨테이너 파라미터는 `docker-compose.yml`을 source of truth로 저장하되, credential 값은 `.env` override로 둔다.
- `DESIGN.md`와 `frontend/tokens.css`의 Hallmark Cobalt 토큰, 밝은 Workbench 표면, 얕은 그림자와 절제된 상태색을 관리 대시보드에 적용한다.
- dev 기본 네트워크는 Docker host 모드(`KTDM_DOCKER_NETWORK_MODE=host`)이며, 각 컨테이너는 호스트 정규 포트에 직접 바인딩한다.
- 운영(prod) 공개 주소는 저장소에 커밋하지 않고 gitignore된 `.env`(`KTDM_PROD_URL_*`)에만 두며, registry/대시보드가 이를 읽어 컨테이너별 공개 URL을 표시한다.

---

Pinvi 사용자별 요청 상한 환경 전달은 [설정 계약](pinvi-user-rate-limit-delivery.md)을 따른다.

## 2. 현재 코드 수준

| 영역 | 현재 상태 | 보완 기준 |
|---|---|---|
| 상태 조회 | `GET /api/v1/containers`, WebSocket `/api/v1/ws/status` 구현 | target 단위 상태와 container inspect를 UI에 연결 |
| 제어 | `start`, `stop`, `restart` 구현 | target 단위 `ensure`와 개발환경 `--build` 지원 |
| 로그 | REST 최근 로그, WebSocket 실시간 로그 구현 | CLI `logs`와 UI 상세 패널에서 동일한 대상 기준 사용 |
| 메트릭 | CPU, 메모리, I/O 10초 수집 및 30일 보관 | 컨테이너 상세 화면에서 최근 추세와 현재값 동시 표시 |
| 설정 변경 | compose의 ports, env, volumes, networks 저장 및 재생성 구현 | 입력 검증, secret redaction, 변경 전 diff 표시 |
| CLI | `ktdctl` Python CLI 추가 | 다른 Kor Travel/PinVi 프로젝트에서 의존 Docker 실행용으로 사용 |
| 문서 | DB 모델과 CLI/API target 기준 정리 | 대시보드 상세 패널 구현 시 화면 문서 추가 |

### WebSocket 종료 코드 계약 (C7)

거절은 반드시 handshake(101)를 먼저 완료한 뒤 application close frame으로 전달한다. accept
이전에 close하면 ASGI 규약상 handshake 거절이 되어 uvicorn이 HTTP 403으로 바꿔 보내고,
브라우저 WebSocket API는 4401 대신 1006(빈 reason, `wasClean=false`)만 본다.

| 상황 | 서버 동작 | 브라우저 관측 |
|---|---|---|
| 미인증 · 세션 만료/폐기 · 허용되지 않은 Origin | accept(101) → data frame 0건 → `close(4401, "AUTH_REQUIRED")` | `code=4401`, `wasClean=true` |
| 알 수 없는 `container_id` (`/ws/logs`) | accept(101) → data frame 0건 → `close(4000, "INVALID_CONTAINER_ID")` | `code=4000` |
| 인가 동시성 상한 초과 | accept(101) → data frame 0건 → `close(1013, "TRY_AGAIN_LATER")` | `code=1013` |
| 연결 유지 중 세션 만료/폐기 (`/ws/status`·`/ws/logs` 모두 60초 주기 재검증) | `close(4401)` | `code=4401` |
| docker 접근/스트림 실패 | `{"error": ...}` 1건 → `close(1011)` | `code=1011` |
| 로그 스트림 EOF | `{"error": "로그 스트림이 종료되었습니다."}` → `close(1000)` | `code=1000` |
| 정상 종료 | `close(1000)` | `code=1000` |

- accept가 실패하면 close를 보내지 않는다(다시 pre-handshake 거절로 퇴화한다).
- accept(101)과 close frame 사이 settle 대기는 `KTDM_WS_ACCEPT_CLOSE_SETTLE_SECONDS`로
  조절한다(clamp 범위 `[0, 5]`). ASGI에는 transport drain acknowledgement가 없어 두 write가
  한 TCP 세그먼트로 합쳐지면 프록시 엣지가 close frame을 잘라 브라우저가 1006으로 뭉갤 수
  있다. **기본값 `0.0`은 실측으로 정했다** — 운영 HAProxy TLS 엣지를 경유한 실제 Chromium에서
  `0.25` 10/10, `0.0` 12/12 모두 `code=4401, wasClean=true, data frame 0건`이었고 1006은 한 번도
  나오지 않았다(거절 왕복 264~791ms → 79~373ms). uvicorn 0.28.1의 legacy `websockets_impl`이
  `websocket.close`를 `handshake_completed_event` 뒤에 처리해 서버 단에서 이미 직렬화되기
  때문이다. Map(`T-VN-H11`)이 `0.25`를 쓴 것은 `websockets-sansio` 구현이라 수치가 그대로
  이식되지 않는다. **uvicorn ws 구현이나 프록시 토폴로지를 바꾸면 반드시 재측정한다.**
- 클라이언트는 4401을 종단 상태로 취급하고 재연결하지 않는다. 4401을 소비하지 않으면
  서버 수정은 관측되지 않는다.
- 클라이언트는 서버의 첫 프레임 이전에 소켓에 쓰지 않는다. `onopen`에서 optimistic하게
  보내면 거절 close와 동시 close가 되어 프록시가 RST로 close frame을 자른다.
  `ws_status`의 `receive()`는 keepalive를 허용하지만, 추가한다면 첫 서버 프레임 이후에만 보낸다.
- 재검증 시점은 monotonic deadline에 고정한다. `asyncio.wait`의 timeout을 그대로 쓰면
  프레임이 올 때마다 창이 리셋돼, keepalive를 주기보다 자주 보내는 client가 logout·TTL
  만료를 무한히 우회한다.
- 미인증 peer도 handshake를 완료하게 되므로 거절 경로의 close는 peer의 close echo를
  오래 기다리지 않는다(`_REJECT_CLOSE_TIMEOUT_SECONDS`).
- **인가 동시성 상한**: 동시에 인가(Origin+세션 쿠키 검증) 처리 중인 handshake를
  `KTDM_WS_MAX_PENDING_AUTHORIZATIONS`(기본 `64`, clamp `[1, 10000]`, **프로세스당**)로
  묶고, 초과분은 `1013`으로 흘려보낸다.
  - **이 상한이 묶는 것**: `to_thread` dispatch와 동시 인가 handshake 수, 그리고 유효
    서명 쿠키를 가진 peer에 한해 executor queue 깊이.
  - **묶지 않는 것**: fd, uvicorn protocol 객체, ASGI task, accept/close 소켓 수명.
    flood에서 실제로 고갈되는 자원은 이쪽이므로 이 상한을 DoS 완화로 과신하면 안 된다.
  - 미인증 peer는 **SQLite에 도달하지 못한다**. `validate_session_cookie`는 쿠키가 없으면
    session을 열기 전에 `None`을 돌려주고, DB SELECT는 HMAC 서명 검증 뒤에 있다
    (측정: 미인증 경로 DB session 0건, 호출당 0.2~2.6us). "거절마다 DB 조회가 잡힌다"는
    근거로 이 값을 튜닝하지 말 것.
  - shed 로그는 **상태 진입/해제에서만** 남긴다. 거절 1건마다 기록하면 attacker가 제어하는
    동기 디스크 write가 되어 shed 경로가 완화하려던 경로보다 비싸진다(측정: 거절당
    1039~1207us → 로그 제거 시 57~62us, 4401 경로 285~313us).
  - **per-IP 제한은 쓰지 않는다.** 이 배포의 공개 트래픽은 전부 리버스 프록시 IP 하나로
    도착하고(신뢰 프록시 CIDR이 loopback 전용이라 `X-Forwarded-For`를 신뢰하지 않는다),
    per-IP 버킷은 인터넷 전체를 한 키에 묶어 정상 관리자까지 함께 막는다. per-IP로
    가려면 **먼저** `KTDM_TRUSTED_PROXY_CIDRS`에 프록시 IP를 추가해야 한다(필수 조건).
    `KTDM_TRUSTED_PROXY_SECRET`는 loopback 위조를 막는 추가 방어이지 활성화 스위치가 아니다.
  - **전체 동시 연결 수는 uvicorn `--limit-concurrency`로 막을 수 없다.** h11 구현이
    WebSocket upgrade를 503 검사 **이전에** return하기 때문이다(0.28.1
    `h11_impl.py:221-230`). 연결 수 제한은 프록시에서 건다(HAProxy `maxconn`,
    stick-table 연결률 제한).
- TestClient는 pre-accept close와 accept-then-close를 모두 같은 `WebSocketDisconnect(4401)`로
  보고하므로 계약 회귀는 `backend/tests/test_ws_contract.py`의 ASGI 메시지 시퀀스로 고정한다.

현재 registry가 관리하는 주요 런타임 컨테이너는 다음과 같다(전체 목록은 `config/docker-targets.yml`의 `containers:`). dev 기본 네트워크는 host 모드(`KTDM_DOCKER_NETWORK_MODE=host`)이며, 포트 NAT가 없으므로 각 컨테이너는 호스트 정규 포트에 직접 바인딩한다(컨테이너 내부 포트 = 호스트 포트). 서비스 간 참조는 `127.0.0.1:<포트>`를 사용한다.

| 컨테이너 ID | Docker 컨테이너 | 역할 | 포트(host=container) |
|---|---|---|---|
| `kor-travel-shared-postgresql` | `kor-travel-shared-postgres` | 공용 PostgreSQL / PostGIS (geo·concierge·PinVi·weather·transport의 app·Dagster DB) | `11000` |
| `rustfs` | `kor-travel-rustfs` | Kor Travel/PinVi 계열 미디어 및 원천 데이터용 S3 호환 오브젝트 스토리지 | `12101`, `12105` |
| `grafana` | `kor-travel-grafana` | 다른 앱과도 공통 연계하는 Grafana 시각화 도구 | `12104`(ADR-48) |
| `cadvisor` | `kor-travel-cadvisor` | Docker 컨테이너 리소스 메트릭을 노출하는 cAdvisor Exporter | `12103`(ADR-48) |
| `prometheus` | `kor-travel-prometheus` | cAdvisor Exporter와 앱 메트릭을 수집하고 저장하는 Prometheus | `127.0.0.1:12102`(ADR-48, loopback 전용 — ADR-73 후속) |
| `kor-travel-geo-api` | `kor-travel-geo-api-latest` | `kor-travel-geo` REST API | `12501` |
| `kor-travel-geo-ui` | `kor-travel-geo-ui-latest` | `kor-travel-geo` admin Web UI | `12505` |
| `kor-travel-concierge-api` | `kor-travel-concierge-api-latest` | `kor-travel-concierge` API | `12601` |
| `kor-travel-concierge-mcp` | `kor-travel-concierge-mcp-latest` | `kor-travel-concierge` MCP HTTP | `12602` |
| `kor-travel-concierge-ui` | `kor-travel-concierge-ui-latest` | `kor-travel-concierge` Web UI | `12605` |
| `kor-travel-map-api` | `kor-travel-map-api-latest` | `kor-travel-map` admin API | `12701` |
| `kor-travel-map-dagster` | `kor-travel-map-dagster-latest` | `kor-travel-map` Dagster Webserver | `12702` |
| `kor-travel-map-dagster-daemon` | `kor-travel-map-dagster-daemon-latest` | `kor-travel-map` Dagster daemon | 내부 실행 |
| `kor-travel-map-ui` | `kor-travel-map-ui-latest` | `kor-travel-map` admin Web UI | `12705` |
| `pinvi-api` | `pinvi-api-latest` | PinVi API | `12801` |
| `pinvi-dagster` | `pinvi-dagster-latest` | PinVi Dagster Webserver (`apps/etl/Dockerfile`, code location `pinvi.etl.definitions`, `DAGSTER_HOME=/opt/pinvi/.dagster`) | `12802` |
| `pinvi-web` | `pinvi-web-latest` | PinVi Web UI | `12805` |
| `pinvi-admin-web` | `pinvi-admin-web-latest` | PinVi 관리 화면. [나눴을 때만](ui-password.md) 있다(3.9) | `12806` |

---

## 3. 설정 파일 기반 target 모델

UI/API/CLI는 Docker service 이름을 직접 외우지 않고 앱 관점 target을 사용한다. 공식 target 정의와 의존 관계는 `config/docker-targets.yml`에서 읽는다. 의존 관계는 각 target의 `depends_on`으로 표현되는 **DAG**이며, `ktdctl <target>`은 해당 target의 transitive 의존 폐포를 위상정렬 순서로 실행한다(`dependency_order`는 표시/결정적 정렬용 linearization).

```text
storage -> gra -> cadv -> prom ─┬─ geo ──┐
                                └─ conc ──┴─> map -> pinvi
```

핵심 의존: `geo`와 `conc`는 모두 `prom`에만 의존하며 서로 독립이다(**concierge는 geo에 의존하지 않는다**). `map`은 `geo`와 `conc` 모두에 의존하고, `pinvi`는 `map`에 의존한다. 예를 들어 `ktdctl conc`는 `storage, gra, cadv, prom, conc`만 실행하고(geo 제외), `ktdctl map`은 `storage, gra, cadv, prom, geo, conc, map`을 실행한다. 새 의존성은 `targets.<id>.depends_on`으로 선언한다.

**`docker-targets.yml` 편집 후 재기동 전 검증(GM-11, docker-targets.yml 스키마 검증
잔여로 갱신)**: `registry.load_targets_config()`는 컨테이너 필수 필드·`depends_on`/
`include`/`containers`/`dependency_order`의 참조 무결성·alias 충돌을 fail-close로
검증한다. `MANAGED_CONTAINERS`/`MANAGED_TARGETS`/`TARGET_ALIASES`(registry.py:187-191)는
이제 최초 실제 접근(구독·순회·`in`·`.items()`) 시점에만 이 검증을 실행하는 지연
`Mapping`이다 — 예전에는 이 계산이 모듈 import 시점의 top-level 코드였어서, `ktdctl`은
`--help`조차 argparse가 뜨기도 전에 raw traceback으로 죽었고 **backend(FastAPI)
프로세스 자체의 기동**도 막았다. 지금은 두 프로세스 다 config가 깨져 있어도 뜨는 것
자체는 막지 않는다 — backend는 대신 매 metrics 수집 tick(10초 간격)과 실제 target/
container 조회가 필요한 요청에서 같은 오류를 계속 관측 가능하게 다시 낸다(조용히
사라지지 않는다).

그래도 오타 하나가 서비스 재기동 직후 일부 기능 저하로 이어질 수 있으므로, 편집 후
재기동하기 **전에** 미리 검증하는 습관은 그대로 유지한다. 정식 인터페이스는 CLI
서브커맨드다:

```bash
KOR_TRAVEL_DOCKER_MANAGER_TARGETS_FILE=/path/to/edited/docker-targets.yml ktdctl targets validate
```

exit 0 + `OK`면 안전하게 배포본에 반영하고 재기동한다. exit 1이면 출력된
`{파일} targets.<id>.<필드>: ...` 메시지가 고칠 위치를 정확히 짚는다. `ktdctl`이 아직
설치되지 않은 환경에서는 예전과 같은 python 한 줄로도 동일하게 검증할 수 있다(무거운
`cli.py`/`compose_service.py` import 체인을 타지 않는 `registry.py` 단독 import라
안전하다):

```bash
KOR_TRAVEL_DOCKER_MANAGER_TARGETS_FILE=/path/to/edited/docker-targets.yml \
  <venv>/bin/python -c \
  'from kor_travel_docker_manager.services.registry import load_targets_config; load_targets_config(); print("OK")'
```

| 공식 별칭 | 의미 | 누적 실행 범위 | 대표 별칭 |
|---|---|---|---|
| `storage` | 통합 RustFS | RustFS 실행 및 bucket 복구 | `rustfs`, `s3`, `object-storage` |
| `gra` | 공용 Grafana | `storage` + Grafana Web UI 실행 | `grafana`, `dashboard`, `visualization` |
| `cadv` | cAdvisor Exporter | `gra` + cAdvisor Exporter 실행 | `cadvisor`, `exporter`, `metrics-exporter` |
| `prom` | Prometheus | `cadv` + Prometheus 실행 | `prometheus`, `metrics`, `monitoring` |
| `geo` | 지오코더/리버스지오코더 | `prom` + `kor-travel-geo` API/Web UI 실행 + 원천 데이터 적재 검증 | `kor-travel-geo`, `geocoder`, `reverse-geocoder` |
| `conc` | Kor Travel Concierge | `prom` + `kor-travel-concierge` API/MCP/Dagster code server/Web UI 실행 (geo 비의존) | `kor-travel-concierge`, `concierge`, `agent` |
| `map` | Kor Travel Map | `geo`+`conc` + `kor-travel-map` API/Dagster/Web UI 실행 | `kor-travel-map`, `krtour-map`, `python-krtour-map` |
| `pinvi` | PinVi | `map` + PinVi API/Dagster/Web UI 실행 | `srv`, `main`, `pinvi` |
| `all` | 전체 | `storage`부터 `pinvi`·`weather`까지 전체 순서 | `default` |

`geo` 이후 앱 target은 모두 실제 앱 컨테이너를 이 저장소 compose에서 빌드하고 실행한다. `main`은 독립 target이 아니라 `pinvi`의 호환 별칭이며, 새 자동화에서는 짧은 별칭 `srv`를 사용한다.

로컬 host 포트는 `docs/ports.md`의 정책을 따른다. `12000-12099` 대역은 비어 있다(폐지된 통합 instance와, 2026-09-28 폐지한 `db` target의 자리). PostgreSQL은 공용 instance(`11000`, ADR-44~47·ADR-53) 하나다 — Map의 두 DB도 거기 산다. `storage` 대역의 RustFS는 S3 API `12101`, console `12105`를 사용한다. `gra`는 Grafana `12104`, `cadv`는 cAdvisor `12103`, `prom`은 Prometheus `12102`를 사용한다(ADR-48로 `storage` 대역 안으로 재배치, 자신의 100단위 대역이 아니다 — `docs/ports.md` 참고). `geo` 대역의 `kor-travel-geo`는 API `12501`, Web UI `12505`를 사용한다. `conc` 대역은 `12601`/`12602`/`12605`, `map` 대역은 `12701`/`12702`/`12705`, `pinvi` 대역은 `12801`(API)/`12802`(Dagster)/`12805`(Web)를 사용한다. `kor-travel-docker-manager` 자체 Backend API와 Dashboard Web은 dependency 변화에 흔들리지 않도록 `12901`, `12905`를 사용한다.

### 3.1 `.env` 완전성 — 한 target만 써도 전체 필수 변수가 다 있어야 한다

`docker compose`는 요청한 서비스와 무관하게 파일 전체를 interpolate한 뒤에야 대상을
고른다 — 즉 `up gra`(Grafana, 자체 필수 변수 0개) 한 줄도 Map/PinVi처럼 전혀 무관한
target의 `${VAR:?...}` 하나가 `.env`에 없으면 그 자리에서 그대로 실패한다. Compose
profile로도 피할 수 없다(비활성 profile의 서비스도 interpolate 대상이다 — 실측
확인). 새 worktree/새 개발 환경에서 `.env`를 `.env.example`에서 막 복사했다면, 실제로
쓸 target만 값이 있어도 다른 target들의 `:?` 변수가 전부 비어 있어 **아무 target도**
못 띄운다. `docker compose config --quiet`로 먼저 전체 파일이 interpolate되는지
확인하고, 안 쓸 target들은 값의 정합성이 필요 없으니 placeholder로만 채워도 된다.

### 3.2 호스트 프로필과 `KTDM_HOST` (registry 구현, 운영 전환 예정)

#### 호스트별 Dagster workspace 구현(2026-10-15)

registry의 hosts와 target_hosts에서 shared location을 유도한 workspace.<host>.yaml을 커밋한다.
현재 두 호스트는 각각3개 location이며 default alias workspace.yaml은 default host 파일과 byte동일하다.
다른 호스트의 fallback 파일이 아니며 host-all target은 해당 모든 호스트에 실린다. SSL은 미지정 상태를 유지한다.

Compose는 KTDM_HOST로 호스트 파일을 선택하고 컨테이너 안에서는 기존 workspace.yaml 경로를 사용한다.
default 외 호스트는 KTDM_DAGSTER_WORKSPACE_DIGEST에 선택 파일 SHA256 앞16자리를 설정한다.
기존 frozen transaction이 두 plane의 source 동일성·선택 호스트 경로·두 digest와 파일 같은 bytes를 확인한 뒤 파싱한다.
공개 ensure와 lower Compose가 plane을 실제 시작하는 경로도 converge와 같은 reader를 명령 전달 전에 사용한다.
cutover의 membership과 재생성 digest도 frozen render에서 선택한 같은 source를 쓴다.

ktdctl targets validate의 offline registry/schema 의미는 유지하며 파일·frozen env 효과는 기존 mutation preflight에서 재검증한다.
별도 renderer/봉인/lock을 추가하지 않는다. dagster.yaml은 byte 불변이며 상한 조정은 같은 workload의 별도 실측 후 검토한다.
01b의 lower Compose·backup·pin·remote status 소스 연결은 구현했으며 운영 이전 완료는 별도 검증한다.


registry v2의 `hosts:`·target `host:`·자기 호스트 검증·연결 좌표 파생과 `targets validate --json`은
T-MGR-01a에서 구현했다. Geo·Weather·Transport의 이전된 host 선언을 보존한다. PR #481은 명령별 host 제한(R4),
같은 host의 직접 services/init 범위, 교차 host Compose 의존 간선 제거 및 호스트별 workspace 파생을 구현한다.
consumer origin(R2)의 잔여 작업과 실측 없는 instance 상한 조정은 포함하지 않는다. 두 독립 리뷰·전체 검증·운영 설치와
live 통과는 별도 gate이며, 소스 구현만으로 운영 이전 완료를 판정하지 않는다.
결정·근거는 `docs/decisions.md` ADR-58, 배치는 `docs/platform-topology.md` §10이다.

v1은 host 필드가 없는 기존 개발 fixture에만 loopback으로 호환된다. 운영 설치본은 v2와 명시적 `KTDM_HOST`가
필수이며, trusted wheel의 설치 경로 판정은 환경의 project root와 분리한다. 캐시된 registry를 읽더라도
설치 경로 변경과 `KTDM_HOST`(env·`.env`)는 조회마다 다시 본다. 인터페이스 IPv4 집합(Linux `ip -j -4 address show`,
secondary 주소 포함)은 **프로세스당 한 번** 읽되, 자기 식별이 맞지 않으면 캐시를 비우고 **한 번** 다시 읽는다(부팅 직후
Wi-Fi 주소가 늦게 붙어 첫 probe에 없던 경우가 프로세스 수명 동안 남지 않게). 오류 문구는 "이 장비에 할당된 선언 호스트 없음"
(`none`)과 "둘 이상"을 구분한다. 운영 모드 자기 식별은 "주소가 이 장비에 있는 선언 호스트가 **정확히 하나** ∧ 그것 == `KTDM_HOST`"다 — 선언 주소 둘이
로컬(보조 IPv4·VIP)이면 어느 이름이든 거부한다. 설치기는 flip **전에** 새 release의 `targets validate --json`을 프로세스 env의
`KTDM_HOST` 없이(`.env`만으로) 돌려 위 거부 조건이면 넘기지 않는다(`scripts/install-ktdm-trusted-release`의 `host-identity` 구간).
R1 렌더에서 원격 소유 호스트가 둘 이상인 컨테이너는 이름순 첫 호스트로 풀지 않고 그 connection만 `{host}` 그대로(미해석) 둔다.
목록 순회는 순회당 한 snapshot만 만든다.

**registry.** 최상위 `hosts:`(`<키>: {addr: <IPv4>, default: true|생략}`, default는 정확히 1개)와 target의 `host:`(tenant: `hosts` 키
하나, 생략 = default; infra `storage`/`dagster`/`cadv`: `all`). 로더는 오늘의 unknown-field 거부(`registry.py:373-376`와 같은
모양)로 default 0·2개, IPv4가 아닌 `addr`, `hosts`에 없는 `host:` 값을 `TargetsConfigError`로 거부한다. `all` target의 `include`는
`KTDM_HOST`로 필터해 "이 호스트의 target만"이 된다. 컨테이너의 host 집합 = 그 컨테이너를 service로 갖는 target들의 host 합집합.

**`KTDM_HOST`(root `.env`).** 이 Manager가 어느 호스트인지. 값은 `hosts` 키. **운영 모드에서만 강제**한다 — 운영 모드 = trusted
installer가 만든 release 아래 실행(`.ktdm-source-revision` 존재; `services/compose_references.py:33`,
`services/registry.py:129-132`의 `running_from_trusted_install_root`). 운영 모드에서 값이 비었거나 `hosts[KTDM_HOST].addr`가 이
호스트의 IPv4 주소 집합에 없으면 거부(빈 env가 가드를 뚫지 못하게). 비운영(CI·개발·isolated plane)은 명시했을 때만 검사하고
미설정이면 default 호스트 — 기존 하네스는 무변경.
값의 출처 우선순위는 **비어 있지 않은 프로세스 env → Manager 루트 `.env`**다(`registry._root_env_file_value`). backend만
`load_dotenv`로 `.env`를 올리므로, 이 순서가 없으면 `ktdctl`·설치 래퍼·launcher는 `.env`에 값이 있어도 운영 모드에서
모두 거부됐다(2026-10-15 n150). trusted 설치본은 설치 root의 `.env`만 읽고(`KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE`로 옮길 수
없다), 개발 checkout은 backend와 같은 `get_env_path()`를 읽는다. 어느 출처든 검증은 같다.
프로세스 env의 **빈** `KTDM_HOST=`는 CLI에서 "없음"으로 보고 `.env`로 내려간다. backend는 `load_dotenv`가 이미
있는 키를 덮지 않으므로 빈 값이 남아 같은 순서로 `.env`를 읽는다 — 어느 쪽이든 최종 값이 비면 운영 모드는 거부한다
(fail closed). 운영 모드에서 `.env`가 있는데 이 계정이 읽을 수 없으면 "KTDM_HOST 없음"이 아니라
`Manager root .env is unreadable by this user (<path>); set KTDM_HOST in the process environment`로 거부한다
(비-root cron은 `docs/prod-deployment.md` §3.w).

**명령별 host 규칙(R4).**

| 명령 | 조건 |
|---|---|
| `ensure`·`start`·`restart`·`db-backup`·`pin`·C6c 재구축 | `KTDM_HOST ∈ target의 host 집합`일 때만(`all`은 항상). 아니면 `target geo is on host odroid`로 거부 |
| `stop`·`logs`·`status`(로컬) | **로컬 소켓에 그 컨테이너명이 조회되면** host 무관 — 옛 스택 해체용. 판정은 Docker SDK 조회 성공 여부(효과 기반, label 없음) |
| `status`(원격 target) | `connection`이 `http(s)://`인 항목은 **전부** HTTP probe(`ready_path`나 `health_path`가 있으면 그 주소) → `up`(2xx/3xx) / `auth`(상태 주소가 없는 항목의 401, 떠 있고 로그인 필요) / `denied`(403, 또는 등록한 상태 주소의 401) / `down`(404·5xx 등) / `refused`(연결 거절) / `unreachable`(시간 초과 등); `http(s)://`가 아닌 항목(설명 문자열·gRPC·DB)은 `remote(not probed)`. registry에 방화벽 개방 필드는 없다 — odroid의 HAProxy 전용 포트(`12505`·`12205`·`14002`·`12301`·`12305`·`11001`, `ports.md` "포트를 부르는 곳")는 다른 서버의 Manager를 허용하지 않으면 `refused`나 `unreachable`이 **정상**(거짓 빨강 아님) |
| `targets validate` | 전체 구문 + 자기 호스트 좌표(`--check-coordinates`) + consumer origin 기대값(R2) 대조 + 설치된 `workspace.<host>.yaml` sha256[:16] == digest env(효과) + `--json` |

R4의 직접 소유권은 조회용 `containers` 합집합이 아니라 target의 실행 `services`와 기존 init 선언에서 파생한다.
서비스 설정 변경·reset·전체 Compose 저장·backup·pin writer와 pinned rebuild 진입점도 이 규칙을 사용한다.
전체 Compose 저장의 project/network 공통 변경은 영향을 받을 모든 service의 host 소유권을 요구한다. 저장 자체는
컨테이너를 시작하지 않으며 실제 activation의 의존 폐포는 기존 parser가 읽은 argv와 frozen graph에서 검사한다.
컨테이너 argv나 옵션 값 자리에 있는 `--no-deps` 문자열은 의존 면제의 근거가 아니다.

로컬 Docker에 남은 원격 target 컨테이너는 기존 Docker 상태·stop/log 경로를 유지한다. 로컬에 없거나 Docker가
응답하지 않는 원격 항목만 registry connection을 HTTP 관측한다. 모든 HTTP URL을 최대 4개씩 각 2초 전체 예산으로
조회하고 redirect·재시도·본문 읽기를 하지 않는다. HTTP `up`은 Docker `running`이 아니며 metrics와 로컬 config를
제공하지 않는다. UI의 로컬 제어·inspect·설정도 비활성화한다. gRPC·DB·설명 문자열은 `remote`(미관측)이고,
`unreachable`은 방화벽 구성에서도 정상적으로 생길 수 있는 연결 관측 결과다. 추가 계정·SSH agent·원격 쓰기는 없다.

원격 항목은 앱에 실제로 있는 상태 주소를 `containers.<이름>.health_path`에 적어 그 주소로 본다. 로그인이 필요한 주소를 부르려고
토큰이나 비밀번호를 넣지 않는다. 밖에서는 앱의 gateway로만 부르는 백엔드(forest)는 `health_port`에 gateway 포트를 함께 적는다. gateway가
멈춰도 `down`이나 `refused`로 보인다. 상태 주소가 없으면 `connection`을 그대로 부르고, 이때 401은 떠 있는 것으로 본다. 등록한 상태 주소는
로그인 없이 열려야 하므로 401과 403은 `denied`다. 앱은 답했지만 접근 규칙이 바뀌었거나 등록이 틀렸을 수 있다. 404는 등록이
틀렸을 수 있어 `down`이다. `refused`는 앱이 멈췄을 때와 접속 제한에 막혔을 때 똑같이 나온다. 그 서버에서 컨테이너를 먼저 보고,
떠 있으면 접속 제한을 본다.

`ready_path`는 앱이 요청을 받을 준비가 됐는지(DB 연결 등) 답하는 주소다. 다른 서버에서는 `health_path` 대신 이것을 보고, 앱이 도는 서버의
Manager는 수집할 때마다 loopback으로 부른다. 실패하면 화면의 상태가 "준비 안 됨"이 되고 `ktdm_container_ready`가 0이 되며, 3분 넘게
이어지면 `KorTravelManagerAppNotReady`가 울린다. 화면과 경보에만 쓴다. compose의 상태 점검은 `health_path`를 그대로 부르므로 DB가 끊겨도
Docker의 상태와 `depends_on`은 바뀌지 않고, Manager도 컨테이너를 다시 띄우지 않는다. 앱의 이미지가 이 주소를 열기 전에는 등록하지 않는다.

이 주소가 없는 옛 버전으로 앱을 되돌리면 앱이 정상이어도 "준비 안 됨"으로 보이고, 다른 서버의 화면에는 `down`으로 나오며, 3분 뒤 경보가 울린다.
`health_path`가 200이고 화면이 열리면 앱은 정상이다. 경보는 새 버전을 다시 올리면 풀린다. 옛 버전에 오래 머물 때는 그 앱의 `ready_path`를
뺀 Manager를 설치하고, 새 버전을 올린 뒤 다시 등록한다.

HTTPX는 `backend/constraints.txt`에 고정한 버전만 쓴다. 런타임과 CI가 같은 값을 설치한다.
trusted offline 설치의 해당 host/Python/아키텍처 wheelhouse에도 그 HTTPX와 전이 의존성이 필요하다.
기존 venv의 시험 통과나 backend wheel 생성만으로 새 설치의 resolver 성공을 판단하지 않는다.

**consumer origin(R2).** 형제 서비스 주소는 registry에서 계산한 값과 Compose 기본값이 같아야 한다.
Map은 Geo를, Pinvi API는 Geo·Transport·Weather를 호출한다. Pinvi ETL의 Weather 주소는 유지한다.
비활성 profile을 포함한 실제 소비자 집합은 `backend/tests/test_consumer_origin_defaults.py`에서
Compose를 스캔해 검증한다(`docs/bindings.md` B-6).
**2026-10-16 T-MGR-01c**: 포트는 registry 형제 target의
`consumer_origin`(`http://{host}:<port>`, R1 렌더 — 소비자를 실행하는 target의 호스트 기준)에서 파생하고, `targets validate`가 root
`.env`의 원천 변수 재정의가 그 기대값과 다르면 거부한다(설치기의 flip 전 검사도 같은 명령이라 함께 막는다).

**compose `depends_on`(R7).** 간선은 양끝 서비스의 host 집합이 같을 때만 둔다. tenant 간 의존(`kor-travel-map-api → kor-travel-geo-api`,
`docker-compose.yml:1535`)은 삭제하고 런타임 REST 검증(health probe·fail-open 기동·`failure_kind`; Map은 `kor_travel_geo_preflight_required`
기본 false — Map 저장소 `packages/kor-travel-map-api/src/kortravelmap/api/app.py:700`, 설계 §7.2 R7 인용)으로 대체한다 — `ensure`가 `--no-deps`
없이 의존 closure를 올리므로(`compose_service.py:3572-3589,3714-3719`) 간선이 남으면 geo 플립 뒤 n150 `ensure map`이 geo-api를 n150에
되살린다.

**`ensure` 프리플라이트(T-MGR-05, 2026-10-16 구현 — `services/ensure_preflight.py`).** `up` 전에, `ensure`의 transaction이 이미
`docker compose config --format json`으로 해석한 문서에서 올릴 서비스(+`run` init step one-shot)를 보고 셋을 효과로 확인한다.
(1) **렌더 성공**: 그 해석 자체 — compose 플러그인 부재·렌더 실패면 `compose candidate resolution failed`로 프리플라이트 전에
멈춘다(새로 만든 검사가 아니라 순서만 테스트로 고정). (2) **이미지 arch**: 로컬에 있는 이미지의 `.Architecture` == `docker info`의
`Architecture`(x86_64→amd64·aarch64→arm64로 맞춤; 로컬에 없는 이미지는 빌드·pull이 호스트 플랫폼을 고르므로 보지 않는다).
(3) **쓰기 bind 장치**: root `.env`의 `KTDM_DATA_SOURCE_DEVICE`가 설정됐을 때만, 쓰기 가능 bind 소스마다 `findmnt -n -T <경로>
-o SOURCE`의 장치(`[…]` 앞)가 그 값(읽기 전용 bind — 설정 파일 — 는 보지 않는다; 없는 경로는 가장 가까운 조상). 미설정이면
`findmnt`를 부르지 않는다 — n150 무변경(설치본 렌더 43 서비스로 실측 통과).

**`targets validate --json` 출력.** 현재 성공 응답의 `status: "ok"`·`host`·`targets.<id>.host`를 보존한다.
여기에 `hosts.<key>.addr`를 추가해, Transport 배포 검증이 target의 호스트 키와 실제 registry 선언 주소를
함께 대조할 수 있도록 한다. 주소는 검증된 registry `hosts:`에서 그대로 투영하며 DNS 조회나 원격 연결을 하지 않는다.
각 호스트는 `{"addr": "<IPv4>"}`만 출력하고 `default`·SSH 옵션·인증 정보나 target의 다른 설정은 복사하지 않는다.
호스트 선언이 없는 옛 v1 개발 fixture에서는 `hosts: {}`이며 기존 `host: "local"`·target 출력은 유지한다.
일반 텍스트 성공 출력은 기존 `OK`다. 실패 시 기존 stderr/종료 코드 동작도 바꾸지 않는다. 실제 주소가 이 장비에
할당되었는지에 대한 운영 자기 식별과 `--check-coordinates` 검사는 기존 경계를 그대로 사용한다.

**호스트 차이는 root `.env`뿐이다(R6).** compose 파일은 하나. odroid `.env`에만 있는 키(예정, 값은 T-MGR-02/03/05에서 추가):
`KTDM_HOST`, `KTDM_DAGSTER_WORKSPACE_DIGEST`, `KTDM_POSTGRES_IMAGE`/`KTDM_POSTGRES_CLIENT_IMAGE`, `KTDM_PG_*` 튜닝, `KTDM_DATA_SOURCE_DEVICE`,
호스트별 `KTDM_PROD_URL_*`·`KOR_TRAVEL_DAGSTER_UI_PASSWORD`. 교차 비밀 2개(Map→geo API key, Pinvi→Transport token)는 두 `.env`에 같은 값
— 결박 없이 효과(401/404)로 드러난다(`docs/bindings.md` U-2).

### Dagster worker 시작 RPC와 복구

Dagster 1.13.24의 StartRun은 daemon→proxy와 proxy→API child 양쪽의 일반 gRPC 기본 제한을 사용한다.
60초 제한 뒤 같은 run이 다시 QUEUED가 되면 늦은 worker가 중복으로 판단해 종료할 수 있다.
제한 시간 만료를 미실행으로 간주해 같은 run을 무조건 재전송하지 않는다.

`KTDM_DAGSTER_GRPC_TIMEOUT_SECONDS`는 daemon의 외부 RPC,
`KTDM_GEO_DAGSTER_GRPC_TIMEOUT_SECONDS`는 Geo proxy의, `KTDM_CODE_SERVER_DAGSTER_GRPC_TIMEOUT_SECONDS`는 나머지
code-server(map·pinvi·concierge·weather) proxy의 내부 RPC다. 기본값은 2026-11-24부터 외부 360초·내부 300초다(옛 60초는
odroid run 중복 기동의 원인이었다 — 수집 실패 감사, `x-dagster-code-server-rpc-env` 주석). 내부 < 외부 <
`run_monitoring.start_timeout_seconds=600`을 지킨다. 시작 감시는 `STARTING`부터 세므로 StartRun(최대 300초)과 그 뒤
definitions 적재가 함께 600초 안에 들어야 한다. root `.env`에 옛 예시의 `=60`이 남아 있으면 지운다.
⚠️ 서비스 후보 적용 경로(`apply-core-candidate` 등)는 실행 중 컨테이너의 env를 보존한다 — 이 예산은 compose에서 다시
만드는 경로(pinned 재구축·`activate-concierge`·host compose 재생성)로만 들어간다.
이는 성공 보장치가 아니므로 실제 새 run의 큐 통과와 성공 종료를 확인한다.

일반 RPC 설정은 StartRun 전용이 아니다. 공유 daemon의 다른 일반 RPC도 영향을 받는다.
schedule 60초·sensor 60초·repository 180초·shutdown grace 60초는 명시해 기본값의 연쇄 증가를 막지만,
모든 proxy 내부 경로가 불변이라고 주장하지 않는다. Geo의 배치·메모리·CPU·DB pool·동시성·job 실행 상한은 유지한다.

적용 전 기존 run과 worker를 조회하고 daemon을 먼저 중지한다. 중지 뒤 STARTING과 Geo worker가 없는지 다시 확인한 후
Geo CS를 재생성한다. 실제 child 준비를 확인하고 daemon을 복원한다. 이 동안 다른 테넌트의 schedule·sensor·run 감시는
잠시 중단되지만 기존 foreign CS와 PostgreSQL은 유지한다. workspace 변경은 생성 시 digest도 함께 맞춘다.
실패 이력은 보존하고 별도의 NOOP run 하나로 실제 기동과 부작용 없음을 검증한다. timeout·불명 상태에서는 자동 재제출하지 않는다.

---

## 4. 초기화 및 복구 흐름

`ensure`는 `docker compose up -d` 후 target 순서에 맞춰 idempotent 초기화 단계를 실행한다.

| 단계 | 실행 조건 | 스크립트 | 역할 |
|---|---|---|---|
| RustFS 복구 | `storage` 이상 | `scripts/ensure-rustfs-buckets.sh` | RustFS health 대기 후 `pinvi-media`, `kor-travel-geo`, `kor-travel-concierge`, `krtour-map`, `krtour-uploads` bucket 생성 |

`geo` target은 compose에서 `kor-travel-geo-api`, `kor-travel-geo-ui`를 실행하고, dev 기본 host 네트워크에서 API 컨테이너는 `127.0.0.1:11000`(공용 PostgreSQL)과 `127.0.0.1:12101`(RustFS)을 사용한다. 대시보드와 CLI는 registry에 등록된 컨테이너 이름(`kor-travel-geo-api-latest`, `kor-travel-geo-ui-latest`)을 같은 Docker 대상으로 사용한다.

2026-09-28까지는 `db`의 DB 복구(`scripts/ensure-kor-travel-geo-db.sh`)와 `geo`의 원천 검증(`scripts/verify-kor-travel-geo-source.sh`)이 여기 있었다. 둘 다 옛 geo 전용 instance(`:12500`) **안에서** 도는 스크립트라 그 instance와 함께 뺐다. geo의 database·role은 `kor-travel-shared-db-init-geo`가 공용 instance에 만들고, 원천 데이터 적재 상태는 `kor-travel-geo`가 책임진다.

---

## 5. 공개 인터페이스

### 5.1 CLI

정식 CLI는 백엔드 패키지의 console script인 `ktdctl`이다. 짧은 별칭은 곧바로 `ensure`로 해석된다.

```bash
ktdctl targets list
ktdctl targets validate
ktdctl storage
ktdctl geo --recreate
ktdctl conc --build
ktdctl map --build
ktdctl srv --build
ktdctl gra
ktdctl cadv
ktdctl prom
```

명시형 명령도 유지한다.

```bash
ktdctl status srv
ktdctl ensure geo --build
ktdctl logs storage --follow
ktdctl action kor-travel-geo-api restart
ktdctl inspect kor-travel-shared-postgresql --json
```

다른 Kor Travel/PinVi 저장소에서는 개발 서버 시작 전에 필요한 target만 호출한다.

```bash
ktdctl srv --build
```

**build context는 운영 source 디렉터리가 아니다.** Manager가 Compose에 건네는 문서에서 명시
build(`build`, `up/create/run --build`) 대상 서비스의 local context는 Manager state root 아래
임시 사본으로 바뀐다. 사본은 그 context의 `.dockerignore`(Dockerfile 전용 ignore가 있으면 그것)를
적용하고 디렉터리 `0755`, 파일 `0644`(owner 실행 비트가 있으면 `0755`)로 정규화한다 —
`*_REPO_DIR`이 owner-only(700/600)여도 이미지 안 코드는 비-root `USER`가 읽을 수 있다. 빌드한 이미지에는
사본으로 바꾸기 전 `build` 절(보간이 풀린 build arg 포함)의 sha256을 label
`io.kor-travel-docker-manager.compose-build-sha256`로 싣는다 — pinned 재구축은 이 label이 지금 render와 같은
후보 이미지만 재사용한다.
명시 build가 아닌 명령에서는 `build:` 절을 지워 보내므로 이미지가 없을 때 Compose가 운영
디렉터리에서 조용히 빌드하지 않는다(처음 띄우는 서비스는 `--build`로 올린다). 공용 Dagster plane
수렴(재구축·`dagster-plane converge`)은 **빌드하지 않는다(ADR-67)** — render 이미지(`kor-travel-dagster-host:<내용 해시>`)가 이
호스트에 없거나 내용 label(`io.kor-travel-docker-manager.dagster-host-content`)이 태그와 다르거나 arch가 호스트와 다르면 바꾸기 전에
거부한다. 이미지는 개발 장비(WSL)에서 `scripts/dagster_host_image.py build`로 빌드해 `... load --ssh <host>`로 옮긴다
([prod-deployment.md](prod-deployment.md) §8.2 "host 이미지 운반").
plane을 다시 만들 때는 `up -d --no-deps` 전에 render의 `depends_on` 가운데 조건이
`service_completed_successfully`인 직접 의존(오늘은 `kor-travel-dagster-storage-migrate`)을
`run --rm --no-deps`로 먼저 돌린다(2026-11-23) — 실패하면 plane을 다시 만들지 않는다. 그래서 host 이미지가
바뀐 설치의 storage 준비(Dagster migrate, Manager 소유 `job_ticks` 인덱스)는 `dagster-plane converge` 한 번으로 반영된다.
`ktdctl ensure`는 그러지 않는다 — 설치로 `kor-travel-dagster-host` 태그가 바뀐 뒤에는 개발 환경이면
`ktdctl ensure dagster --build`로, 운영 박스면 옮긴 이미지로 `ktdctl ensure dagster`(빌드 없이)로 올린다(없으면 pull 오류로
컨테이너 변경 전에 실패한다). Concierge
`compose-boundary activate-concierge`도 `--no-build`로 재생성한다. 구현은
`services/build_context_export.py`.

#### `ktdctl pin` — Map·PinVi pinned revision registry

pinned revision은 더 이상 소스코드 상수가 아니라 **root 소유 JSON registry 파일**에
있다. 값은 파일에 있어도 검증은 코드가 소유한다 — canonical URL 집합, 40-hex 형식,
role 순서(map→pinvi), pinset digest 재계산 대조가 로드마다 실행되고 하나라도 어긋나면
fail-close한다. 따라서 파일을 편집해 임의 저장소를 가리키게 만드는 것은 코드 수정
없이는 불가능하다. 부재·파싱 실패·digest 불일치도 **상수 폴백 없이** fail-close다.

```bash
ktdctl pin show [--json]     # 현재 pin·digest·회전 메타·차단 목록 (읽기 전용)
ktdctl pin verify [--json]   # registry·execution 결박과 공개 사본 strict 정합 (읽기 전용)
ktdctl pin init --confirm    # 호스트 최초 1회 (기본 seed: config/runtime-pins.seed.json)
ktdctl pin rotate --role map|pinvi --revision <40-hex> --reason "..." --confirm
ktdctl pin rotate-pair --map-revision <40-hex> --pinvi-revision <40-hex> --reason "..." --confirm
ktdctl pin block <pinset-sha256> --reason "..." --confirm
ktdctl pin rollback --to <pinset-sha256> --reason "..." --confirm
ktdctl pin show-pending [--json]        # 대시보드가 남긴 회전 요청 (읽기 전용)
ktdctl pin apply-pending --expect-revision <40-hex> --confirm   # 요청 적용 (root 전용)
ktdctl pin clear-pending --request-id <id> --confirm
```

- **경로**: 설치 root(`/opt/kor-travel-docker-manager`)에서 실행하면 기본값이 자동으로
  배포 트리 밖(`/var/lib/kor-travel-docker-manager/`)을 가리킨다. trusted installer는
  설치할 때마다 새 release 디렉터리로 설치 root symlink를 넘기므로 registry가 트리 안에
  있으면 다음 release 설치가 회전 결과를 조용히 덮어쓰기 때문이며, **트리 안 경로로의
  회전은 거부된다**.
  저장소의 `config/runtime-pins.seed.json`은 추적되는 **읽기 전용 seed**이고 회전 대상이
  아니다. 운영 registry와 `runtime-pins.<digest>.json` 보존본은 백업 대상에 등재한다.
- **파일 무결성**: 읽을 때마다 `lstat`으로 일반 파일·소유자(root 또는 자기 자신)·
  group/other 쓰기 금지를 확인하고, 위반하면 값을 쓰지 않고 fail-close한다.
- **공개 사본**: registry는 root `0600`이라 비-root backend가 읽지 못한다. root가
  실행하는 `pin init`/`pin rotate`/`pin rotate-pair`가 secret 없는 `0644` 공개 사본을 함께 쓰고
  (`KTDM_RUNTIME_PINS_PUBLIC_FILE`), 조회 API는 그 사본을 읽는다. 설치 root에서의
  기본 경로는 registry와 **다른 트리**(`/var/lib/kor-travel-docker-manager-public/`)다 —
  registry 트리는 installer가 매 설치마다 `0700`으로 되돌려 비-root가 traverse할 수 없다.
  사본이 registry보다 오래되면 `stale`, 사본 없이 registry를 직접 읽었으면 `degraded`,
  둘 다 읽을 수 없으면 `unknown`으로 표시하고 값을 추측하지 않는다.
- **배포 상태에는 공개 view가 없다(ADR-51 D-1)**: 배포 상태는 root private state의
  `deploy-status.json` 하나이고 공개 사본을 두지 않는다. v6 generation 공개 사본의 reader —
  `GET /api/v1/pinned-runtime/generation`, `pin publish-generation`, `pin verify`의
  `generation_*` 키, rebuild preflight의 generation 판정 — 는 지웠고 대체하지 않는다(기록된 손실).
  배포 완료는 root가 `deploy-status.json`·rebuild `result.json`으로 보고, M05 launcher는
  `pin verify`와 M05 driver `--preflight`(committed 배포 기록 대조)의 종료 코드로 판정한다.
  커밋의 v6 manifest·공개 사본 쓰기도 ADR-51 D-2에서 지웠다. 공개 트리에 남은 옛
  `pinned-runtime-generation-v6.json`·`pinned-runtime-rebuild-v8.json`은 무시된다(지우는 것은 선택 —
  [`prod-deployment.md` §8.1](prod-deployment.md)).
- **재기동 불요**: 로드는 mtime·size·inode 스탬프로 캐시를 무효화하므로 pin 회전은
  실행 중 Manager에 즉시 반영된다.
- **회전 이력과 롤백**: rotate는 digest를 자동 계산하고 이전 registry를
  `runtime-pins.<old-digest>.json`으로 보존하며 `history`에 사유·주체·직전 pinset을
  남긴다. `pin rollback`은 그 보존본으로 원복하되 **차단된 pinset으로는 원복하지
  않는다**.
- **대시보드 회전 요청(2-step)**: 대시보드는 registry를 쓸 수 없으므로 회전 **요청**만
  별도 파일(`/var/lib/kor-travel-docker-manager-requests/`, `0600`)에 남기고, 적용은
  root의 `pin apply-pending --expect-revision <40-hex> --confirm`이 한다. 적용 시
  요청에서 취하는 것은 role과
  40-hex revision, 표시용 문자열뿐이며 URL·digest·차단 목록은 코드와 registry에서 다시
  만든다. 요청 이후 pin이 바뀌었으면 거부하고 요청을 남겨 둔다. 상세 계약은
  [`runtime-pin-registry.md`](runtime-pin-registry.md) §7-1.

#### pinset lifecycle — terminal candidate 차단

registry는 현재 pin뿐 아니라 **재시도가 금지된 pinset 목록**(`blocked_pinsets`)도
소유한다. 이전에는 이 규율이 Manager 코드의 d9 상수 3종과 kor-travel-map·pinvi 저장소
문서의 수기 목록에만 있어서, 어긴 실행을 막는 기계 게이트가 없었다.

- **조건 없는 차단**(`phase` 없음) — 그 pinset의 모든 실행을 금지한다.
  `rebuild-pinned`가 **어떤 mutation보다 먼저** 거부한다. 해소 경로는
  `ktdctl pin rotate-pair`로 새 Map·PinVi pinset을 만드는 것뿐이다(의도적으로 `pin unblock`은 없다).
- M05처럼 Map·PinVi compatibility pair를 바꿀 때는 `ktdctl pin rotate-pair`만 사용한다.
  terminal current pinset의 role별 `pin rotate`는 intermediate tuple을 만들지 않도록 거부된다.
- **phase 한정 차단** — 그 pinset으로의 회전·rollback만 막는다. 옛 journal 재개 차단은
  journal 재개와 함께 없어졌다(ADR-51 B3). rebuild 시작 게이트는 관여하지 않는다.
- `pin rotate`/`pin rotate-pair --block-previous`는 직전 pinset을 terminal로 등재한다. 회전 사유가
  "직전 candidate가 실패로 끝났다"인 경우의 표준 사용법이다.
- **차단 하한선은 코드가 소유한다.** registry가 손상되거나 오래된 사본으로 시딩돼도
  d9 계열 historical 차단은 유지된다 — 목록은 데이터, 하한선은 코드다.
- `pin verify`는 현재 pinset이 재시도 금지 상태이거나 registry/execution 공개 사본이
  없거나 손상됐거나, execution 결박이 current가 아니거나 pair 회전이 미완이면 비정상 종료한다.
  digest가 맞다는 이유만으로 0을 반환하면 운영자가 rebuild 직전에 잘못 안심하게 되기 때문이다.
  v6 generation 공개 사본은 ADR-51 D-1부터 읽지 않는다 — 배포가 현재 pinset으로 끝났는지는
  M05 driver `--preflight`가 root-only `deploy-status.json`으로 판정한다.
- 의도적으로 `pin unblock`은 제공하지 않는다. 해소 경로는 새 revision으로의 회전이다.

### 5.2 API

| 메서드 | 경로 | 설명 |
|---|---|---|
| `GET` | `/api/v1/targets` | 앱 관점 target 목록과 의존 순서 |
| `POST` | `/api/v1/targets/{target}/ensure` | target 서비스를 `docker compose up -d`로 실행하고 초기화 단계 수행 |
| `GET` | `/api/v1/containers` | 관리 컨테이너 상태 목록 |
| `GET` | `/api/v1/containers/{container_id}/inspect` | Docker inspect 핵심 정보의 redacted 요약 |
| `POST` | `/api/v1/containers/{container_id}/action` | `start`, `stop`, `restart` — stop/restart는 컨테이너의 `stop_grace_period`까지 기다린다(§7) |
| `POST` | `/api/v1/containers/{container_id}/config` | compose 파라미터 저장 및 그 서비스만 재생성(`--no-deps`, §7) |
| `POST` | `/api/v1/containers/{container_id}/reset` | 허용된 개발 lifecycle에서 기본 설정으로 복구 및 그 서비스만 재생성(`--no-deps`, §7) |
| `GET` | `/api/v1/containers/{container_id}/logs` | 최근 로그 |
| `GET` | `/api/v1/containers/{container_id}/metrics` | 최근 메트릭 이력 |
| `POST` | `/api/v1/auth/login`, `/api/v1/auth/logout` | 관리자 세션 로그인·로그아웃 |
| `GET` | `/api/v1/auth/me` | 현재 관리자 세션 확인 |
| `GET` | `/api/v1/backups` | 전용 PostgreSQL 백업 산출물 목록(디스크 manifest — 무엇이 실제로 남았는지의 권위) |
| `POST` | `/api/v1/backups/{role}` | 백업 생성을 시작하고 `202` + job id를 돌려준다. 동시 실행은 `409` |
| `GET` | `/api/v1/backups/{role}/jobs[/{job_id}]` | job 상태 폴링. `/jobs`는 새로고침 뒤 재접속용 최신 job |
| `GET` | `/api/v1/runtime-pins` | pinned revision·pinset digest·회전 이력·차단 목록·대기 중인 회전 요청. registry 회전은 root `ktdctl pin rotate`/`pin rotate-pair`/`pin apply-pending` 전용이라 이 route는 registry를 쓰지 않는다 |
| `POST/DELETE` | `/api/v1/runtime-pins/requests[/{id}]` | 회전 **요청** 기록·취소. 적용은 root `ktdctl pin apply-pending --expect-revision <40-hex> --confirm` 전용이다 |
| `GET` | `/api/v1/deployment-readiness` | 재구축 사전 점검(관측 전용). 무엇도 pull하지 않으며 호스트를 읽지 못하면 `unknown` 행으로 떨어진다. 검사하지 않기로 **결정한** 항목은 `unavailable_checks`로 이유와 함께 노출한다. 검사 4종: Compose 단일 파일, 사이드카 필수 스크립트, 고정 PinVi revision의 역할 부트스트랩 계약, Map 후보 빌드의 고정 Python base image |
| `GET` | `/api/v1/pinned-rebuild/preflight` | 재구축을 지금 시작할 수 있는지의 판정(관측 전용). 현재 execution의 terminal 여부는 root `pin verify`로만 확인할 수 있어 `can_start`는 늘 false다(공개 generation 판정은 ADR-51 D-1에서 없어졌다). `.env`의 배포 모드가 rehearsal/rebuildable이 아니면 `MODE_NOT_REBUILDABLE` 차단, 모드를 읽지 못하면 `MODE_UNVERIFIABLE`(확인 불가)이다. 상태는 `ok`·`blocked`·`unverified` 셋이다(journal 재개 경고 `warnings`/`attention`은 ADR-51 B3에서 없어졌다). **실행 route가 아니다** — 재구축은 root를 요구하므로 payload는 차단 사유와 실행할 명령만 준다 |
| `GET` | `/api/v1/source-status` | 설치 기록·작업 사본·실행 중 이미지·계약 일치·환경 완결성(관측 전용) |
| `GET` | `/api/v1/system/disk-usage` | `docker system df`를 사람 말로 번역. 정리(prune)는 파괴적이라 CLI에만 있다 |
| `GET` | `/api/v1/admin/login-audit-events` | 관리자 로그인·로그아웃 감사 이벤트. 아이디는 등록된 계정과 같을 때만 적고, 다르면 `다른 아이디`로 적는다. 사유 `records_dropped.<건수>`는 줄을 따로 남기지 않은 거절의 수다 |
| `GET/POST/DELETE` | `/api/v1/admin/public-api-keys...` | public API key 관리 |
| `POST` | `/api/v1/admin/password` | 관리자 비밀번호 회전(`current_password`·`new_password`). `.env` 단일 키만 다시 쓰고 재기동 없이 즉시 적용되며 응답은 `{"ok": true}`다. 배포가 재개하지 않으므로 재구축 journal 가드·승인 입력은 없다 — `GET /api/v1/admin/password/preflight`와 `acknowledge_pinned_rebuild_invalidation`은 ADR-51 B3에서 지웠다 |
| `WS` | `/api/v1/ws/status`, `/api/v1/ws/logs/{container_id}` | 상태·로그 실시간 스트림 |

`ensure`는 Docker SDK가 아니라 `docker compose`를 인자 배열로 실행한다. 반면 stats, logs, inspect, 개별 action은 Docker SDK를 유지한다.

---

## 6. UI 방향

대시보드는 관리 작업에 집중한다. 마케팅 hero나 장식 이미지를 넣지 않고, `DESIGN.md`와 `frontend/tokens.css`의 룩앤필을 아래 방식으로만 반영한다.

- 밝은 Cobalt page/card surface, `--color-line` 구분선, `--radius-card`/`--radius-panel`을 기본 표면으로 사용한다.
- `--color-brand`는 선택·주요 조치·작은 상태 강조에만 사용하고, 의미 없는 gradient·glass 효과를 추가하지 않는다.
- 상태 테이블은 dense dashboard 형태를 유지하고, 반복 카드 남용을 피한다.
- 상세 패널은 컨테이너 선택 시 오른쪽 drawer 또는 modal로 열어 inspect, mounts, networks, env redaction, 최근 로그, 최근 메트릭을 함께 보여 준다.
- 파라미터 편집은 변경 전 diff와 재생성 경고를 표시하고, credential literal 입력은 `.env` 사용을 안내한다.

---

## 7. 안전 규칙

- Docker 관리 대상은 registry에 등록된 target과 container로 제한한다.
- target registry의 공식 source of truth는 `config/docker-targets.yml`이며, 임시 하드코딩 target을 API/CLI에 추가하지 않는다.
- 외부 공개 인증, 사용자 계정, 멀티테넌시 기능은 v1 범위가 아니다.
- `docker compose` 실행은 반드시 문자열 shell이 아니라 인자 배열로 수행한다.
- inspect와 로그 출력에서 secret 성격의 environment 값은 redaction한다.
- compose 파일은 구조 설정을 저장하고, 비밀번호와 API key는 `.env` 또는 `.env.local`에 둔다.
- 대시보드의 config 변경·reset·없는 컨테이너의 start는 그 서비스 하나만
  `up -d --force-recreate --no-deps <svc>`로 재생성한다. compose는 의존 서비스를 만들거나 시작하거나
  healthy를 기다리지 않고, config hash가 어긋난 의존 서비스(예: 정의가 바뀐 Manager를 설치한 뒤 재기동
  전의 공용 PostgreSQL)도 재생성하지 않으며, one-shot 의존(`kor-travel-shared-db-init-*`,
  `kor-travel-weather-migrate`)도 다시 돌리지 않는다. 의존 서비스는 먼저 따로 올린다(production에서는
  호스트에서). compose가 0으로 끝나면 API도 성공을 보고하므로, 공용 PostgreSQL이 내려간 채 테넌트
  컨테이너를 시작하면 DB 없이 뜬 컨테이너가 남는다.
- `stop`/`restart`(`ktdctl action <id> stop|restart`, `POST /api/v1/containers/{container_id}/action`)는
  컨테이너 자신의 grace(compose `stop_grace_period` → `Config.StopTimeout`, 공용 PostgreSQL은 ADR-52의
  300초)를 docker에 `timeout`으로 넘긴다. Manager가 소유한 컨테이너면 그 시간 내내 host 변경 lock을
  쥐고, 이 lock은 기다리지 않으므로 그 사이의 rebuild·install·대시보드 변경은 곧바로 거부된다
  (`another Manager mutation is already active`). grace를 선언하지 않은 컨테이너는 docker 기본 10초 뒤
  SIGKILL이다. ADR-53으로 Map 전용 instance가 퇴역해, Manager가 관리하는 PostgreSQL은 grace를 선언한
  공용 instance 하나다.
- 포트 `11000`, `12101`, `12102`, `12103`, `12104`, `12105`, `12501`, `12505`, `12601`, `12602`, `12605`, `12701`, `12702`, `12705`, `12801`, `12802`, `12805`, `12901`, `12905`는 Kor Travel/PinVi 계열 프로젝트가 공용으로 사용하므로 임의 변경하지 않는다(Prometheus/cAdvisor/Grafana는 2026-09-21 ADR-48로 `12401`/`12301`/`12205`에서 `12102`/`12103`/`12104`로 재배치됐다). 비워진 `12205`는 2026-10-08부터 weather Web이 쓴다(ADR-57, OPNsense HAProxy weather backend의 자리).

### 7.1 작업이 만든 컨테이너는 그 작업이 끝날 때 정리한다

**한 작업이 띄운 컨테이너는 그 작업이 끝나면 내린다.** 디버깅·검증·일회성
재현으로 올린 것이 대상이다. 상시 운영 스택은 여기 해당하지 않는다 —
무엇이 상시인지는 소유자가 정하고, 판단이 서지 않으면 내리지 말고 묻는다.

근거는 정돈이 아니라 **실패 모드**다. n150은 메모리 14GB 단일 호스트이고,
M05 격리 one-shot은 그 위에 Map 스택 + PinVi 스택 + Playwright runner를
한꺼번에 올린다. 남은 여유가 모자라 나는 ENOMEM은 단순 실패가 아니라 이
저장소가 반복해서 마주친 **소각 경로들의 방아쇠**다 — driver가 본문 진입 후
OOM-kill되면 `finally`의 terminal block이 돌지 않고, 같은 압박으로 registry
관측(fork 2개)도 함께 실패한다. 그 조합이 pinset candidate 1개 + 1~2시간을
태운다(`docs/journal.md` 2026-09-02, `scripts/run-m05-isolated-e2e-once` 헤더).

즉 정리해야 할 것은 **떠도는 잔여물**이지 서비스가 아니다. 잔여물이 쌓이면
긴 one-shot이 쓸 여유가 그만큼 줄고, 그 대가가 후보 소각이다.

규칙:

- 작업 중 띄운 컨테이너·네트워크·볼륨은 그 작업이 끝나는 즉시 내리고 지운다.
  재부팅에도 안 뜨게 하려면 `docker update --restart=no <name>` 후 `docker stop`.
- 실패로 중단된 실행이 남긴 잔해도 같다. M05 격리는 `m05i-map-<txn>` /
  `m05i-pinvi-<txn>` 이름을 쓰므로 `docker ps -a --filter name=m05i`로 확인한다.
- **남이 띄운 것을 임의로 내리지 않는다.** 여러 에이전트와 사람이 같은 호스트를
  쓴다. 자기가 띄운 것만 정리하고, 남의 것이 걸리면 소유자에게 확인한다.
  상시 스택(weather·concierge·geo·transport·prometheus 등)은 기본이 유지다.
- 긴 one-shot 전에는 **현재 여유를 측정하고 기록**한다(`free -g`, `docker ps -q | wc -l`).
  부족하면 스택을 내리는 대신 소유자와 일정을 조율한다.
- 무엇을 왜 내렸는지와 되돌리는 명령을 작업 기록에 남긴다
  (`docker update --restart=unless-stopped <name> && docker start <name>`).

### 7.2 Concierge 소비자 read 키 배포

`kor-travel-map`의 Concierge feature pull은 루트 `.env`의
`KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_API_KEY` 한 값을 유일한 secret source로 사용한다.
base compose가 이 값을 실제 fetcher를 실행하는 Dagster·Dagster daemon에 같은 이름으로 주입한다.
map API에는 사용하지 않는 read secret을 주입하지 않는다.
Concierge BFF/operator용 static `API_KEYS`를 소비자에 공유하거나, gitignore된
`docker-compose.override.yml`에 key literal을 반복하지 않는다.

prod 전환 순서는 다음과 같다.

1. 최신 Concierge API/UI를 배포하고 실제 Alembic runner로 `upgrade head`를 실행한다. DB head
   `20260713_0017`과 scope migration `20260713_0016`의 `scope` `NOT NULL`·`read|admin` CHECK를
   각각 확인한 뒤 API/MCP/Dagster code server/UI를
   서비스별로 재생성한다. UI의 admin hash/session secret이 비어 있지 않고 실제 로그인 POST가
   200+`Set-Cookie`, 잘못된 비밀번호가 401인지 확인한다.
2. Concierge 관리 UI/API에서 소비자·owner·발급일을 식별할 수 있는 label로 DB `read` scope 키를
   발급하고, DB에는 hash만 남았으며 발급 audit가 기록됐는지 확인한다.
3. manager의 gitignore된 prod `.env`는 mode `0600`으로 유지한다. trusted `/opt` release는 canonical
   Compose execution root이고 home checkout은 runtime source가 아니다. `docker-compose.override.yml`는 쓰지 않는다
   — 옛 legacy override는 2026-08-26 1회성 `stage/retire-legacy-override`로 root `.env`에 이관을 마쳤고 그 두 명령은
   2026-11-02에 지웠다. Concierge 재생성의 공식 경로는 `ktdctl compose-boundary activate-concierge --confirm` 하나다
   (아래 6·8, prod-deployment §7). read 키는 `.env`의 단일 변수에만 저장하며 Map API·Dagster·daemon key/base URL
   literal을 다른 파일에 만들지 않는다.
4. Dagster·Dagster daemon을 재생성한다. 과거 배포에서 map API에 같은 환경변수가 들어갔다면
   map API도 한 번 재생성해 과거 secret을 제거한다. map API에는 해당 key env가 없음을 확인한다.
   `.env`와 두 수집기 컨테이너의 값을 한 프로세스 안에서 constant-time 비교해
   `nonempty && all_equal`의 성공 여부와 exit code만 확인한다. 값·길이·digest는 출력하지 않는다.
5. n150에서 Concierge backend를 직접 호출한다. 먼저 `limit=1`로 snapshot과 changes를 각각
   2페이지까지 요청해 cursor가 실제 다음 페이지를 가리키는지 검증한다. 이어 `page_size=200`으로
   두 모드를 끝까지 순회해 전체 건수와 export ID 무중복을 확인한다. cursor는 opaque라 크기를
   비교하지 않는다. `has_more=true`면 unseen `next_cursor`가 필수이고 그 값을 다음 요청에 그대로
   쓰며, `has_more=false`면 non-null cursor여도 종료한다. 빈 최종 page의 입력 cursor echo도
   허용한다. 실제 Dagster 컨테이너 fetcher는 `endpoint=snapshot|changes`, `cursor=None`,
   `page_size=200`을 각각 명시해 두 모드의 전체 결과를 소비한다. read 키의
   `DELETE /api/v1/destinations/0`과 `GET /api/v1/settings`가 403이고 응답이 admin scope 부족을
   가리키는지 확인한다. 데이터가 2페이지보다 적다면 cursor 검증을 합격으로 처리하지 않는다.
6. 기존 static 키가 BFF와 공유돼 있으면 먼저 BFF/operator key를 회전한다. 새 static admin 키를
   `KOR_TRAVEL_CONCIERGE_API_KEYS=old,new`와 `KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY=new`에 함께
   반영한다. C6c는 backend key가 allowlist의 exact member인지 값 비노출으로 검증한다.
   Concierge API는 `KOR_TRAVEL_CONCIERGE_APP_ENV=production` 및
   `KOR_TRAVEL_CONCIERGE_API_AUTH_ENABLED=true`를 root authority로 명시해야 하며, 이 둘이 local/false이면
   C6c 검증이 재생성 전에 실패한다.
   `ktdctl compose-boundary activate-concierge --confirm`이 deployment lock 안에서 API/MCP/Dagster code server/UI를
   canonical single-file source로 재생성한 뒤 실제 로그인 POST와 BFF 호출을 다시 확인한다. canonical
   rehearsal/rebuildable과 production 모두 고정 host 변경 lock(`global-mutation.lock`)을 사용한다(ADR-51 C-2).
   production의 일반 `ensure`는 이 경로에 사용할 수 없다.
7. 모든 smoke가 통과한 뒤에만 `KOR_TRAVEL_CONCIERGE_API_KEYS=new`으로 구 static 키를 제거하고
   API/MCP/Dagster code server를 재생성한다. 구 키 401, 새 admin 키의 내부 API 200, read 키의 공급 GET 200·
   내부/write 403, UI 로그인 200+`Set-Cookie`를 다시 확인한다.
8. 성공 시 key/cookie 임시 파일을 즉시 삭제한다. 실패 시 root `.env`에서 구 static 키를 allowlist에 임시 재등록하고
   `ktdctl compose-boundary activate-concierge --confirm`으로 API/MCP/Dagster code server/UI를 재생성하며 incident와 조치
   시점만 기록한다.

2026-07-13 n150 전환에서는 위 절차를 다음 결과로 완료했다.

- snapshot·changes의 `limit=1` 2페이지 cursor 검증이 모두 통과했다.
- `page_size=200` 전체 순회는 두 모드 모두 8페이지, 1,416건이었고 export ID 중복이 없었다. 실제
  Dagster 컨테이너 수집기도 두 모드에서 각각 1,416건을 반환했다.
- map API를 재생성해 사용하지 않는 read secret을 제거했고, Dagster·Dagster daemon만 `.env`의
  동일한 read key를 가진다는 값 비노출 동등성 검증을 통과했다.
- static admin 교체 후 구 키 401, 신규 admin GET 200, read 공급 GET 200, read 내부/write 403을
  확인했다. UI 로그인 POST 200+`Set-Cookie`, BFF settings 200, 잘못된 비밀번호 401도 재확인했다.
- 성공 뒤 key/cookie 임시 파일과 secret 포함 제한권한 백업을 모두 삭제했다.

### 7.3 Pinvi 직결과 Map provider 키 주입

- Pinvi API만 `PINVI_KOR_TRAVEL_TRANSPORT_BASE_URL`(기본 Odroid 내부 gateway 12301)과
  `PINVI_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN`을 같은 이름의 루트 설정에서 받는다. 후자는 Transport의
  `TRANSPORT_SERVICE_EXPORT_TOKEN`과 일치해야 한다. Map 서비스 토큰과는 분리한다. Map·브라우저·Dagster에
  전달하지 않는다. 빈 값은 렌더 호환용이며 전환 승인이 아니다. 전환 절차는 7.3b를 따른다.
  Map의 다른 공급자가 쓰는 `KRTOUR_MAP_DATA_GO_KR_SERVICE_KEY` 등은 유지한다.
- Pinvi API만 forest API의 주소와 토큰을 `PINVI_KOR_TRAVEL_FOREST_BASE_URL`과 `PINVI_KOR_TRAVEL_FOREST_SERVICE_TOKEN`으로 받는다.
  토큰은 forest의 `FOREST_SERVICE_EXPORT_TOKEN`과 같은 값이다. 32자 이상이고 다른 서비스의 토큰·키와 달라야 한다. 둘 다 비우면 forest는 꺼진다.
  - `pinvi-api`를 만드는 명령은 하나만 있거나 값이 규칙에 맞지 않으면 바꾸기 전에 거절한다. 다른 앱의 명령은 막지 않는다. 토큰이 forest의 것과
    같은지는 확인하지 않는다.
  - **켜기**: 이 배선이 든 Manager를 설치하고 root `.env`에 두 값을 넣은 뒤 `pinvi-api`를 Compose에서 다시 만든다.
    - `run-pinned-rebuild-once`는 두 값을 넣는다. 같은 pair면 이미지를 빌드하지 않고 설정이 달라진 컨테이너만 다시 만든다.
    - `service-release apply-core-candidate pinvi`는 실행 중인 환경을 옮기므로 **두 값이 들어가지 않고, 거절하지도 않는다.** 이 경로로 이미지를 바꿨다면
      `ktdctl service-release recreate pinvi --group core --only pinvi-api --confirm`을 이어서 실행한다. 토큰을 바꿀 때도 같다.
    - 다시 만들면 실행 중인 환경과 root `.env`의 다른 차이도 함께 들어간다. 먼저 7.5b처럼 비교한다.
  - 산사태 예보 안내는 `PINVI_LANDSLIDE_NOTICE_ENABLED`로 따로 켠다. 기본은 `false`다. forest의 산사태 첫 수집이 성공한 뒤 `true`로 바꾸고 위와
    같은 방법으로 `pinvi-api`를 다시 만든다.
  - 끝나면 컨테이너의 환경에 두 이름이 있고 비어 있지 않은지(값은 출력하지 않는다)와 PinVi에서 숲·산 장소 상세가 열리는지 확인한다.
- `KOR_TRAVEL_WEATHER_SERVICE_READ_TOKEN`은 Odroid Weather API의 같은 이름 값과 일치해야 하는 읽기 전용
  자격이다. 관리자 자격과 분리한다. N150에서는 pinvi-api만 `PINVI_KOR_TRAVEL_WEATHER_SERVICE_TOKEN`으로
  받는다. 기존 `PINVI_KOR_TRAVEL_WEATHER_BASE_URL`의 `/v1/service/weather/*`에 사용한다.
  구 구성과의 렌더 호환을 위해 빈 값은 허용하지만, 빈 상태로 직결 전환을 진행하지 않는다(7.3d).


Map API에는 provider credential을 하나도 주입하지 않는다. provider 조회·수집은 Dagster 경계에서
수행하며, 제거된 `KOR_TRAVEL_MAP_API_*_SERVICE_KEY`와 legacy
`KOR_TRAVEL_MAP_DATA_GO_KR_SERVICE_KEY`가 빈 값으로라도 API container environment에 존재하면 Map
entrypoint 또는 Manager C6c preflight가 기동 전에 거부한다. Map API compose의 `command`와
`entrypoint` override도 금지해 immutable image의 migration·fail-close entrypoint를 우회하지 못하게 한다.
기동 뒤 runtime inspect에서도 Map image가 봉인한 `Entrypoint=["/app/docker/api-entrypoint.sh"]`,
`Cmd=null`과 provider environment 부재를 다시 확인한다. Compose의 `command`·`entrypoint`
override는 계속 금지한다.

과거 `KRTOUR_MAP_*` 이름을 source로 쓰면 `.env`에 현재 이름의 key가 있어도 빈 문자열이
컨테이너로 전달된다. 따라서 override에 bare key나 secret literal을 반복하지 않는다. 변경 뒤에는
resolved config 전체를 출력하지 말고 `docker compose config --quiet`를 실행한 뒤, 한 프로세스
안에서 `.env`와 수집 컨테이너 값을 constant-time 비교하고 API 컨테이너에는 provider runtime
변수가 없는지 확인한다. 검증 결과는 `nonempty && all_equal` 같은 불리언만 남기며
실제 값·길이·digest는 로그에 남기지 않는다. API 컨테이너에는 제거된 provider runtime 이름이
하나도 없어야 한다.

### 7.3a Map MOIS 원천 SQLite volume (Map ADR-108)

MOIS Phase A 원천 SQLite(약 5GB)는 `kor-travel-map-dagster-code-server`의 internal named volume
`kor-travel-map-mois-source`에 둔다. run worker가 그 컨테이너의 자식이므로 다른 Map 서비스에는 붙이지
않는다. 경로(`KOR_TRAVEL_MAP_MOIS_SOURCE_DB_PATH`)와 mount target은 같은 변수
`KOR_TRAVEL_MAP_DOCKER_MOIS_SOURCE_DIR`(기본 `/opt/dagster/state/mois`)에서 나오고,
`backend/tests/test_map_mois_source_volume.py`가 그 규칙을 고정한다. 옛 `/tmp/mois_source.db`는 컨테이너
overlay라 재생성마다 사라지고 root 디스크를 압박했다. 옛 변수 `KOR_TRAVEL_MAP_DOCKER_MOIS_SOURCE_DB_PATH`는
더 읽지 않는다.

- **설치 순서.** 기본 디렉터리는 Map Dagster 이미지가 appuser 소유로 만든다. 새 named volume은 처음 붙을 때
  이미지 디렉터리의 소유자를 물려받으므로, **그 디렉터리를 가진 Map 이미지로 pair를 먼저 회전한 뒤** 이
  compose를 설치한다. 옛 이미지에 먼저 붙으면 volume이 root 소유로 생겨 appuser가 쓰지 못한다 — 그때는 비어
  있는 volume을 지우고(`docker volume rm kor-travel-docker-manager_kor-travel-map-mois-source`) code-server를
  다시 만든다.
- **첫 적재.** volume은 비어 있으므로 `mois_localdata_source_sync`를 한 번 돌려 채운다(실측 약 24분).
- **이름.** `name:`/`external`을 두지 않는다 — resolved 이름이 compose project에서 파생되어 격리 스택은 자기
  volume을 갖는다(아래 named volume 규칙).

### 7.3b Map Valkey

`kor-travel-map-valkey`(n150 `127.0.0.1:12704`)는 **Map의 주소 조회 캐시로 다시 쓴다. Map 코드가 준비될 때까지 컨테이너를 그대로 둔다**(소유자 결정
2026-12-22). 컨테이너와 볼륨을 멈추거나 지우지 않고, root `.env`의 `KOR_TRAVEL_MAP_VALKEY_PASSWORD`도 남겨 둔다. `docker compose down`이나
`--remove-orphans`를 쓰지 않는다. Transport(12304)와 Weather(12204)의 Valkey는 다른 것이다.

지금 배포한 Map은 이 Valkey를 쓰지 않는다. 서비스와 볼륨 선언은 #750이, 감시는 #753이 지웠으므로 Manager는 이 컨테이너를 감시하거나 다시 띄우지
않는다. 돌던 채 호스트를 재부팅하면 Docker가 다시 띄운다(`unless-stopped`). 서비스 정의와 환경 변수, 감시는 Map 쪽 요구가 정해지면 따로 더한다.

2026-12-22 읽기 전용 확인: 접속한 클라이언트가 없고, 실행 중인 컨테이너의 환경에 이 저장소를 가리키는 것이 없다. 남은 키 92개는 옛 날씨 상태다.

**옛 Map으로 되돌리기.** Map `720d37752`(#1707, 2026-12-21)보다 앞의 이미지는 교통·날씨 상태에 이 Valkey를 쓴다. 없어도 기동은 하지만 상태 적재
작업이 실패하고 상태 조회가 503이다(나머지 기능은 그대로). 그보다 먼저 막는 것은 DB다. 같은 병합이 migration `482_retire_transport_operations`를
더해서, 그 앞의 이미지는 지금 DB의 revision을 알지 못한다. 따라서 **`720d37752`보다 앞으로는 이미지만 바꿔서 되돌릴 수 없다.** 482 이전의 DB
백업, #750 이전의 Manager, 이 Valkey 컨테이너와 볼륨이 모두 있어야 한다. `720d37752`부터 지금까지의 이미지는 Valkey가 필요 없다.

### 7.3c Weather 승인 export 파일 저장소

Weather의 승인 export 파일은 API와 code-server가 함께 읽는다. 자체 개발 Compose와 별개로
Manager의 두 활성 runtime에 `KOR_TRAVEL_WEATHER_SERVICE_EXPORTS_ENABLED`를 같은 값으로
전달하며 기본값은 `false`다. artifact 경로와 mount는 YAML anchor에서 공유한다.
`backend/tests/test_weather_service_exports_compose.py`가 flag, 경로와 mount의 동등성 및
다른 서비스로의 전파 부재를 검증한다.

project 범위 named volume `kor-travel-weather-export-artifacts`를 두 runtime의
`/var/lib/kor-travel-weather`에 RW로 붙이고, 실제 artifact 하위 경로는
`/var/lib/kor-travel-weather/exports`다. mount 루트 아래에 Weather가 디렉터리0700,
guard0600, 파일0400을 만든다. API도 파일 guard를 열기 때문에 RW가 필요하다.
현재 두 이미지는 같은 root UID를 사용하며, UID 변경 시 교차 읽기 권한을 다시 검증한다.
migrate와 shared daemon에는 파일 mount가 필요하지 않다. sensor 평가는 code-server에서 실행한다.

운영에서는 먼저 Docker data-root와 이 volume의 실제 Mountpoint가 NVMe에 있는지 확인한다.
eMMC fallback이나 NVMe 부팅 조건을 추가하지 않는다. 컨테이너 교체는 이 volume을 지우지
않으며, 명시 volume 삭제는 승인 파일 손실이다. 재생성에는 Weather의 정상 수집·승격이 필요하다.
비어 있는 새 volume을 기존 승인 DB에 붙인 상태에서 flag를 켜지 않는다.

설정 추가가 배포·활성화를 뜻하지 않는다. Weather migration/API·code-server source 일치,
파일 보존·복구, 전체 provider 준비, snapshot pin/GC, ARM 비용과 실제 소비자 수용을 확인한 뒤
별도 활성화한다. 자동 publisher의 기본 STOPPED와 shared daemon의 기존 실행 상태를 유지한다.

### 7.3d Pinvi 날씨 직결

아래는 #747에서 #748로 넘어가는 중간 단계다. 교통 경유 제거는 그 뒤 7.3b를 따른다.

#### 날씨 직결 전환과 원복

1. **#747 기준선 유지.** 기존 실행본과 설정을 보존한다. 구 Map 적재나 Pinvi의 Map 날씨 경로가 필요하면
   이 변경의 Compose로 재생성하지 않는다. Manager 설치와 앱 교체는 별개이며, 기존 실행 환경을 보존하는
   후보 적용만으로 옛 자격이 사라지지 않는다.
2. **Odroid Weather 먼저.** 기존 Weather 전용 Compose에서 로컬 Valkey와 게시 자료의 최신성, 읽기 전용
   인증 성공·미인증 거부 및 Pinvi에 필요한 위치 해석·일괄 조회·경보·지도 범위를 확인한다. Weather의 관리자
   자격, export 설정, 로컬 Valkey 및 중앙 Prometheus 수집은 그대로 둔다.
3. **Pinvi 직결.** 7.3의 주소와 읽기 전용 자격으로 API를 전환한다. 여행·공유·상세·지도와 자료 없음·오류
   처리를 확인한다. 읽기 자격이 비었거나 Map 날씨 호출이 남아 있으면 중단한다. Map 교통·장소의 서비스
   인증과 Pinvi ETL의 기존 Weather 주소는 유지한다.
4. **Map 정리.** 기존 날씨 소비자가 없고 전용 일정 6개의 상태와 진행 중 실행을 대조한 후 승인된 절차로
   날씨 작업을 정지하고 종료를 기다린다. Map의 날씨 작업·경로 제거본과 이 구성으로 전환한다.
   Map 코드 서버에 Weather 주소·관리자 토큰·제한 시간이 없고 Pinvi API에 예전 Map 날씨 스위치·시간·동시성
   변수가 없는지 이름만 확인한다. 구 root 설정은 새 구성에서 보간하지 않는다. 실행 중인 컨테이너 및
   후속 작업 환경까지 확인해야 한다. 원문이나 렌더 결과를 기록하지 않는다.
5. **원복.** 직결 확인 전 실패하면 #747과 기존 앱을 유지한다. 이미 Map을 전환했다면 먼저 승인된 이전
   구성·이미지·자격으로 Map 공급 경로와 게시 상태를 확인한 뒤 구 Pinvi로 복귀한다. 일정은 보존한 상태만
   복원한다. 기존 교통·과거 자료와 볼륨은 삭제하지 않는다.

`backend/tests/test_docker_service_config.py`와 `backend/tests/test_compose_references.py`가 제거한 설정과
Weather 자격을 Map API·코드 서버로 다시 전달하는 후보를 검사한다.

### 7.4 Map↔PinVi canonical ops read/cancel principal

PinVi API는 Map의 canonical `/v1/ops/datasets*`와 `/v1/ops/pipeline*` 조회, 그리고
`POST /v1/ops/pipeline/executions/import_job/{job_id}/cancel`만 사용한다. 브라우저 BFF secret,
public service token, trusted CIDR을 재사용하지 않는다.

Map dataset grid의 행 identity는 provider/dataset display pair가 아니라
`provider_dataset_id × sync_scope × operation_key`다. Manager와 PinVi는
`/v1/ops/datasets/{provider_dataset_id}?sync_scope=...&operation_key=...`를 exact membership
detail URL로 검증하며, refresh operation이 없는 catalog-only 행의 null `operation_key`만 query에서
생략한다. 따라서 같은 dataset의 형제 operation을 한 행으로 접거나 legacy
`/v1/ops/datasets/detail?provider=...&dataset_key=...` URL을 허용하지 않는다.

Map API의 production fail-closed 설정은 ops pair만으로 완결되지 않는다. ADR-23에 따라 manager
`.env`는 admin proxy secret, API-only service token, API-only cursor signing secret도 서로 다른
값으로 보관한다. admin proxy secret은 Map API와 Map UI BFF에만 전달하고 cursor 값은 Map
API 외 service에 전달하지 않는다. service token은 Map API와, 같은 값의 사본으로 PinVi API
(`PINVI_KOR_TRAVEL_MAP_SERVICE_TOKEN`, 장소 등 Map 서비스용)에만 전달한다.
Compose가 필수 원천을 복사하며 C6c runtime 격리는 pinvi-api의 그 이름에서 정확히 그 값만 허용한다.
장소 상세 카드의 국립공원·보호지역 플래그 `PINVI_MAP_CONTAINING_AREAS_ENABLED`(Map `GET /v1/features/{id}/containing-areas`)는
PinVi 앱 기본값이 `false`지만 compose 기본 `true`다(Map 국립공원 경계 운영 적재 뒤 소유자 결정, 2026-11-28; root `.env`의 `false`가 kill switch).
이미지 라이선스 스위치 둘도 pinvi-api**에만** 간다(2026-11-29, 둘 다 compose 기본 `true` = PinVi 앱 기본값):
`PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED`(PinVi ADR-080 — 공공누리 제2·4유형 표시, 비상업 서비스인 동안 켠다; **상용화 시
`false`**)와 `PINVI_UNVERIFIED_HERITAGE_IMAGES_ENABLED`(PinVi ADR-081 — 공공누리 유형 미확인 국가유산 이미지, 내부 테스트 단계
한정; **정식 공개 전(국가유산청 회신 전) `false`**). 뒤의 것은 Map 쪽 짝 `KOR_TRAVEL_MAP_ALLOW_UNVERIFIED_HERITAGE_IMAGES`
(Map ADR-126 개정, compose 기본 `true`)와 함께 내린다 — 그 Map 스위치는 Map API(공개 상세에서 즉시 비움)와 code-server(run
worker 적재)가 **같은 원천 변수**로 받는다(legacy-dagster의 옛 webserver·daemon은 받지 않는다). 적용은 pinned 재구축으로
해당 컨테이너 재생성(7.5c와 같다).
개인정보 보존기한 파기 스위치 둘(PinVi ADR-083, #826)은 **compose 기본 `false`**다(= PinVi 앱 기본값 — 되돌릴 수 없는 삭제라
배포로 켜지 않는다). `PINVI_RETENTION_EXECUTE_ENABLED`(관리자·예약 실행 공통 kill switch)와
`PINVI_RETENTION_AUTO_EXECUTE_ENABLED`(매일 KST 04:45 예약 실행)는 둘 다 pinvi-api와 pinvi-dagster-code-server(KST 05:30
`pinvi_pii_retention`이 두 값이 모두 켜지고 승인이 유효할 때만 예약 영수증 실패·2일 멈춤을 알린다)가 같은 원천 변수로 받는다.
켜는 순서: root `.env`에 둘 다 `true` → **`run-pinned-rebuild-once`로** 재구축(`apply-core-candidate pinvi`는 후보 env를 새로
만들어 root `.env` 값을 보존하지 않는다) → 04:45 뒤면 약 10분 뒤, 아니면 그날 04:45 뒤 PinVi `/admin/retention`의 예약 dry-run
영수증 확인·승인 → 승인 24시간 뒤부터 실제 파기(PinVi runbook `retention-execution.md` §4.1). **멈출 때는 두 값 모두 `false`** →
재구축(기동 때 꺼져 있으면 살아 있는 승인이 무효가 된다). **백업 복원·DB 복제 전에는 `PINVI_RETENTION_EXECUTE_ENABLED=false`로
내리고 재구축한다** — 복원한 DB의 승인 행으로 예약 파기가 다시 무장되지 않게.
관리자 로그인 기록을 두는 달 수는 `PINVI_ADMIN_AUTH_EVENT_RETENTION_MONTHS`(기본 12, 12~240)이다. 지난 기록은 위 파기가 켜져 있을 때만 지운다.
root `.env`에서 바꾼 뒤 짝 배포나 `compose up`으로 컨테이너를 다시 만들어야 반영된다. 이미지만 바꾸는 `apply-candidate`나 `apply-core-candidate`는 실행 중인 환경을 옮기므로 반영되지 않는다.
짝 배포는 앱을 멈추기 전에 `pinvi-admin-bootstrap`으로 값을 읽어 보고, 범위를 벗어나면 거기서 멈춘다.
Map TourAPI 부가 서비스(Map ADR-130 — 관광사진 장소 이미지·고캠핑 캠핑장·두루누비 코스)의 서비스별 kill switch
`KOR_TRAVEL_MAP_TOURAPI_{PHOTO_GALLERY,GOCAMPING,DURUNUBI}_ENABLED`(compose 기본 `true` = Map 설정 기본값 — 빈 값은 bool 검증을
깨므로 `:-true`)와 하루 호출 상한 `…_DAILY_BUDGET`(빈 기본 = Map 코드 기본 900)은 Map code-server(run worker)**에만** 간다.
끄면 그 asset이 원천을 부르지 않고 실패로 멈춘다(저장값 그대로). 적용은 pinned 재구축으로 code-server 재생성(7.5c와 같다).
profile은 `production`, public API key gate는 `true`, debug route는
`false`, feature 관리 REST는 `true`로 candidate에 고정한다. Map metrics는 인증된 Prometheus scrape 경로가 없는 동안 endpoint를
`false`로 명시해 무인증 fallback과 startup drift를 함께 차단한다. host network admin proxy의
trusted CIDR는 `127.0.0.1/32`·`::1/128` exact JSON으로 명시한다. 실제 값·길이·digest는 로그에
남기지 않고 shape, 상호 불일치, 허용 service별 존재 여부만 증거로 남긴다.

- manager `.env`가 `KOR_TRAVEL_MAP_API_OPS_READ_TOKEN`,
  `KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN`, `KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN`의 단일 source다.
  세 값은 각각 32자 이상이고 공백 문자가 하나도 없으며 서로 달라야 한다.
- Map API에는 세 값을 같은 이름으로 전달한다. PinVi API에는 read/cancel만 각각
  `PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN`과 `PINVI_KOR_TRAVEL_MAP_OPS_CANCEL_TOKEN`으로 전달한다.
  fixture token은 Map의 exact fixture lifecycle route와 `service:docker-manager` actor에만 결박되어
  PinVi나 Map UI/Dagster에는 전달하지 않는다.
- mode는 추론하지 않는다. 개발 PC는 `KTDM_DEPLOYMENT_ENVIRONMENT=local`,
  `PINVI_ENVIRONMENT=development`, `KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED=false`, n150은 각각
  `production`, `production`, `true`를 명시한다. 세 값이 없거나 서로 맞지 않으면 manager는 어떤
  container도 변경하기 전에 중단한다.
- PinVi API의 Map 주소는 `PINVI_KOR_TRAVEL_MAP_ADMIN_BASE_URL`이며, manager host-network
  기본값은 `http://127.0.0.1:${KOR_TRAVEL_MAP_API_CONTAINER_PORT}`이다. publish port가 아니라 Map
  process의 실제 bind port를 사용한다. production은 host network·loopback·bind port 일치를
  preflight에서 강제한다.
- Map Dagster·daemon·UI와 PinVi Web·Dagster에는 위 token을 전달하지 않는다. `docker inspect`로
  검증할 때도 값을 출력하지 말고 서비스별 존재 여부와 constant-time 동등성 boolean만 남긴다.
- read token은 GET에만 사용한다. cancel token은 exact import-job cancel endpoint에만
  사용하며 schedule command, refresh policy, update request mutation은 같은 token으로도 403이어야
  한다.

### 7.4a 2차 배포 운영 스위치 (Map ADR-130·131·132, PinVi ADR-082 — 2026-12-01)

Map·PinVi 서비스는 env_file 없이 compose `environment` 키만 받는다. 그래서 아래 이름은 배선이 없으면 root `.env`로 끄거나
바꿀 수 없다(코드 기본값으로만 돈다). 모두 비밀이 아니다 — 가림 규칙(`secret_scrub.SENSITIVE_KEY_PARTS`)에 걸리지 않으므로
값을 출력해 확인해도 된다. Map·PinVi 설정은 모르는 env를 무시하므로(Map `extra="ignore"`) 그 기능이 든 이미지가 배포되기
전에는 이 배선이 무해하다.

| env | 받는 서비스 | compose 기본 | 끄면·바꾸면 | 정본 |
|---|---|---|---|---|
| `KOR_TRAVEL_MAP_WIKIPEDIA_ENABLED` | `kor-travel-map-api`·`kor-travel-map-dagster-code-server`(같은 원천 변수) | `true` | API: 공개 상세가 판정 표를 읽지 않고 즉시 `visitor_info_supplements=[]`. job `place_wikipedia_supplements`: 외부 호출 없이 판정 행을 전부 지운다(관리자 차단 목록은 남는다 — 다시 켜면 처음부터 판정) | Map ADR-131 §7 |
| `KOR_TRAVEL_MAP_WIKIPEDIA_RUN_PLACE_BUDGET` | code-server | 빈 값 = Map 기본 1,000 | run 한 번이 새로 판정하는 장소 수 상한(1~100,000). 내부 테스트 단계 첫 run은 100~300 | Map runbook `wikipedia-supplements.md` §1 |
| `PINVI_WIKIPEDIA_ENABLED` | `pinvi-api` | `true` | PinVi 상세 카드의 `introduction_supplements=[]` — PinVi에서만 숨긴다(Map을 끄면 PinVi에도 오지 않는다) | PinVi ADR-082 |
| `KOR_TRAVEL_MAP_TOURAPI_PHOTO_GALLERY_PUBLIC_ENABLED` | `kor-travel-map-api` | `true` | 공개 상세에서 관광사진 갤러리 이미지를 즉시 뺀다(저장 표·관리자 화면은 그대로). 적재는 `…_PHOTO_GALLERY_ENABLED`(code-server)가 따로 끈다 | Map ADR-130 결정 8 |
| `KOR_TRAVEL_MAP_STANDARD_CITY_PARKS_ENABLED` | code-server | `true` | `feature_place_standard_city_parks`가 원천을 받기 전에 재시도 없이 실패로 멈춘다(기존 Feature는 은퇴하지 않고 남는다) | Map ADR-132 결정 10 |
| `KOR_TRAVEL_MAP_STANDARD_RURAL_EXPERIENCE_VILLAGES_ENABLED` | code-server | `true` | `feature_place_standard_rural_experience_villages` — 위와 같다 | Map ADR-132 결정 10 |
| `KOR_TRAVEL_MAP_STANDARD_RETIRE_MAX_ABSENT_RATIO` | code-server | 빈 값 = Map 기본 0.10 | 두 표준데이터 적재의 은퇴 가드 상한(0~1, 1.0이면 가드를 끈다). 원천이 정말 줄었음을 확인한 run 한 번만 올리고 되돌린다 | Map ADR-132 |
| `KOR_TRAVEL_MAP_MCST_THEME_ATTACH_MODE` | code-server | `off` | 문체부 테마 목록을 기존 장소에 붙인다(`dry_run`은 개수만 센다). 장소를 합친 뒤 수집을 멈춘 채 `apply`로 바꾸고 code-server를 다시 만든다. 합친 뒤 `off`로 적재하면 옛 목록이 내린 장소를 다시 잡으므로 되돌리기가 아니다. 모르는 값이면 Manager가 code-server를 만들기 전에 멈춘다 | Map ADR-121, Map runbook `mcst-theme-transition-r4.md` |

표준데이터 세 이름과 기본값은 Map #1588(`feat/standard-data-files`, head `ffa7cf3c`)에서 확정됐다. 셋 다 Dagster 적재
asset(`kortravelmap.dagster.assets`)만 읽고 Map API는 읽지 않으므로 code-server에만 간다.

**장소를 합친 뒤의 붙임 모드.** 아래 두 경우에는 오타가 아니어도 모드가 `off`로 돌아간다.

- Manager를 이 이름을 넘기지 않는 앞 버전으로 되돌린 뒤 code-server를 다시 만들 때
- root `.env`에서 이 줄이 빠지거나 빈 채로 code-server를 다시 만들 때

그래서 합친 뒤에는 Manager를 되돌리거나 code-server를 다시 만들기 전에 문체부 수집 일정을 멈춘다. 다시 만든 뒤에는 일정을 켜기 전에
컨테이너가 받은 값이 `apply`인지 본다. 빈 줄이나 `off`가 나오면 일정을 켜지 않는다.

```bash
sudo docker exec "${KOR_TRAVEL_MAP_DAGSTER_CODE_SERVER_CONTAINER:-kor-travel-map-dagster-code-server-latest}" \
  printenv KOR_TRAVEL_MAP_MCST_THEME_ATTACH_MODE
```

- **기본값 형식.** 스위치는 앱 기본값과 같은 `${…:-true}`다(빈 값은 bool 검증을 깬다). 숫자는 빈 기본 `${…:-}`다 — Map 설정이
  `env_ignore_empty`라 비면 Map 코드 기본값을 쓴다. 숫자를 compose에 적으면 Map 기본값과 두 정본이 된다.
- **배선하지 않은 위키백과 조정값.** `KOR_TRAVEL_MAP_WIKIPEDIA_{UNMATCHED_RECHECK_DAYS,REQUEST_INTERVAL_SECONDS,REVISION_SETTLE_HOURS,USER_AGENT}`는
  Map 코드 기본값(180일·0.5초·48시간·`kor-travel-map/<판> (+공개 저장소 URL)`)이 운영값이다. 호출 간격은 Map이 Wikimedia Robot
  policy를 스스로 지키고(직렬·하한 0.2초·느린 응답 뒤 5초·`Retry-After`가 15분을 넘으면 run 정지), 재판정 주기·안정 시간은 정책값이라
  schedule을 켤 때 Map ADR-131을 개정하며 정한다. User-Agent에는 이메일을 넣을 수 없다(Map 검증이 거부). Map ADR-131 §7도 "ENABLED
  밖은 기본값이면 배선하지 않아도 된다"고 적는다. 바꿀 일이 생기면 그때 배선한다. 결박: `test_unwired_wikipedia_knobs_and_the_retired_pet_budget_reach_no_service`.
- **반려동물 예산 제거.** Map이 `detailPetTour2`를 쓰지 않게 되어(Map ADR-126 개정 2026-11-30)
  `KOR_TRAVEL_MAP_VISITKOREA_DETAIL_PET_DAILY_BUDGET`을 compose·`.env.example`에서 지웠다. root `.env`에 남은 줄은 어느 컨테이너로도
  가지 않으니 지워도 된다.

**켜고 끄는 절차**(바꾸는 것도 같다):

1. root `.env`에서 값을 고친다. Map 위키백과 kill switch는 Map API·code-server가 같은 변수 한 줄을 읽으므로 둘이 갈라질 수 없다.
2. 이 배선이 든 Manager가 설치돼 있는지 본다(`pin verify`).
3. **`run-pinned-rebuild-once`로 재구축한다**(7.7) — compose에서 컨테이너를 다시 만드는 경로라 root `.env` 값이 들어간다. 같은
   pair면 빌드·migration 없이 수렴만 하며 env가 바뀐 컨테이너만 다시 만든다.
   ⚠️ **`service-release apply-core-candidate map|pinvi`는 쓰지 않는다** — 실행 중 컨테이너의 env를 보존하고 revision만 바꾸므로
   root `.env`의 새 값이 들어가지 않는다(7.5a와 같은 이유).
4. 확인: 해당 컨테이너에서 `printenv <이름>`(비밀 아님). 위키백과를 껐으면 Map 공개 상세의 `visitor_info_supplements`가 빈 목록인지
   보고, Dagster에서 `place_wikipedia_supplements`를 한 번 돌려 판정 행을 지운다(`purged` — Map runbook `wikipedia-supplements.md` §4).
   표준데이터를 껐으면 다음 적재 run이 "적재가 꺼져 있다" 실패로 멈추는 것이 정상이다 — 그 schedule·sensor를 함께 멈출지는
   Map 운영 판단이다. 은퇴 가드 상한을 올린 run이 끝나면 값을 비우고 다시 재구축한다.

**code-server 하나만 다시 만들기.** 바꿀 값이 code-server에만 가면(위 표) 짝을 재구축하지 않아도 된다. 재구축은 Map과 PinVi를 모두 멈췄다 띄운다.
이 방법은 Manager의 값 검사를 거치지 않으므로 아래 확인을 빠뜨리지 않는다. 짝 고정값과 실행 기록은 바뀌지 않는다.

1. Map의 실행 중 run이 0인지 본다. 컨테이너를 다시 만들면 그 안에서 도는 수집이 끊긴다. 바꾸는 값을 읽는 일정은 멈춰 둔다.
2. root `.env`를 고친다. 전역 잠금을 잡고, 파일이 조금 전에 본 것과 같은지(해시)와 같은 이름의 줄이 이미 있는지 먼저 본다. 고치기 전 사본은 release 밖의
   root 전용 폴더에 `cp -p`로 두고, 원래 파일에 써서 소유자와 권한을 유지한다. 고친 뒤 사본과 견줘 뜻한 줄만 바뀌었는지 본다.
3. **지금 도는 이미지를 명령에서 지정한다.** root `.env`의 `KOR_TRAVEL_MAP_DAGSTER_IMAGE`는 도는 이미지와 다를 수 있어, 그냥 렌더하면 다른 이미지로 뜨거나 실패한다.
   이미지는 태그가 아니라 전체 sha256으로 적는다(아래 `IMG`).

   ```bash
   R=/opt/kor-travel-docker-manager; G=/run/lock/kor-travel-docker-manager/global-mutation.lock
   S=kor-travel-map-dagster-code-server; IMG=$(sudo docker inspect --format '{{.Image}}' "$S-latest")
   sudo stat -c '%u:%a:%h' "$G"    # 0:600:1이 아니면 멈춘다
   # 사본이 없으면 아래 up은 아무것도 하지 않는다
   up() { sudo test -s "${KEEP:?}/before.json" || return 1; sudo flock -n -E 75 "$G" env KOR_TRAVEL_MAP_DAGSTER_IMAGE="${IMG:?}" docker compose --project-directory "$R" --env-file "$R/.env" \
     -f "$R/docker-compose.yml" up -d --no-deps --no-build --pull never --force-recreate "$@" "$S"; }
   # KEEP은 2번의 root 전용 폴더다. 비밀값이 들어 있으니 화면에 내지 않는다. 비어 있으면 쓰지 않는다
   sudo docker inspect "$S-latest" | sudo sh -c 'umask 077; cat > "${1:?}/before.json"' sh "${KEEP:?}"
   up --dry-run                         # 이 컨테이너 하나만 Recreate로 나와야 한다
   # 여기서 Map의 실행 중 run이 0인지 다시 본다. 1번에서 본 뒤에 시작한 run이 있으면 끝날 때까지 기다린다
   up --wait --wait-timeout 900         # 종료 코드 75는 다른 Manager 작업이 도는 중이라는 뜻이다
   ```

   미리 보기에는 다른 컨테이너도 `Running`으로 나온다. 바뀐다는 뜻이 아니다. 다른 컨테이너에 `Running`이 아닌 표시가 있으면 멈춘다.

4. 확인한다: `printenv <이름>`이 새 값인지, 이미지가 `$IMG` 그대로이고 healthy인지, `ktdctl pin verify`가 0으로 끝나는지, Dagster에서 Map 위치가
   열리고 일정·센서의 이름이 전과 같은지. `docker inspect`를
   앞의 사본과 견줘 환경 변수는 뜻한 이름만 바뀌고 이미지, 네트워크, 마운트, 자원 제한, 보안 설정은 같은지도 본다(값은 출력하지 않는다). 모두 맞은 뒤에 멈춘 일정을 켠다.
5. 실패하면 `.env`를 사본으로 되돌리고 3번의 `up`으로 다시 만든다. 그 사이 다른 작업이 `.env`를 고쳤으면 통째로 덮지 말고 더한 줄만 되돌린다.

### 7.5 T-VN-40 PinVi canonical snapshot principal

canonical collection snapshot은 기존 ops read/cancel principal과 별도의 두 ServiceToken을 쓴다.
manager `.env`의 `PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN`과
`PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN`은 함께 설정하거나 함께 비워야 한다. 각각
32자 이상·공백 없음이어야 하며 서로와 기존 C6c 보호 credential을 재사용할 수 없다.

- ordinary PinVi API에만 두 원시 token을 각각 같은 이름으로 전달한다. PinVi Web·Dagster·admin
  bootstrap과 Map의 모든 원시 token surface에는 전달하지 않는다.
- Manager가 frozen environment에서 각 SHA-256을 파생해 Map API에만
  `KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256` 및
  `KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256`로 전달한다. Map은 digest만
  소비하며 원시 token을 받지 않는다.
- 원시 pair 없이 digest만 주입하거나, 선언한 digest가 파생값과 다르거나, 한 token만 설정하면 raw·resolved
  Compose preflight가 container mutation 전에 중단한다. T-VN-40 rollout receipt가 pending인 동안
  빈 pair는 legacy compatible-pair를 위해 허용한다.

**PinVi → Map AI 공개보강 동기화**

- Manager 루트 `.env`에 `PINVI_KOR_TRAVEL_MAP_ENRICHMENT_TOKEN` 원문만 설정한다.
  공백 없는 인쇄 가능 ASCII 32~512자를 쓰며 장소 조사 토큰과 기존 서비스·운영 자격은 재사용하지 않는다.
  비워 두면 공개보강 자격을 전달하지 않는다. 조사 작업자 활성화 여부와 무관하다.
- `pinvi-api`만 원문을 받는다. Manager는 Compose 환경을 확정할 때 원문에서
  `KOR_TRAVEL_MAP_API_PINVI_ENRICHMENT_TOKEN_SHA256`을 계산해 `kor-travel-map-api`에만 전달한다.
  현재 검증값을 파일에 따로 저장하지 않는다. 원문 없이 검증값만 지정하거나 두 값이 맞지 않으면 적용 전에 거절한다.
- 교체할 때만 `KOR_TRAVEL_MAP_API_PINVI_ENRICHMENT_TOKEN_SHA256_NEXT`에 다른 토큰의 SHA-256을
  소문자 16진수 64자리로 설정한다. 이 값도 Map API만 받는다. 아래 순서로 바꾸고 마지막에 비운다.
  확인할 때는 각 API의 설정 여부만 보고 원문과 두 검증값은 출력하지 않는다.

**키를 멈추지 않고 바꾸기**: Map API는 서버끼리 쓰는 키마다 이름 뒤에 `_NEXT`를 붙인 다음 키를 하나 더 받는다. 이 이름을 읽지 않는
이전 Map 이미지에서는 아무 일도 하지 않는다. 비우면 지금 키만 통한다.

1. `KOR_TRAVEL_MAP_API_<이름>_NEXT`에 새 키를 넣고 Map API를 다시 만든다. `_SHA256_NEXT`에는 새 키의 SHA-256을 넣는다.
2. 지금 키를 새 키로 바꾸고 `_NEXT`에는 옛 키를 넣은 뒤 Map API와 PinVi를 다시 만든다. Map이 두 키를 모두 받으므로 PinVi가 바뀌는 동안에도
   끊기지 않는다. SHA-256으로 받는 키는 PinVi 쪽 원문만 바꾸면 Manager가 다시 구한다. `_SHA256_NEXT`에는 옛 키의 SHA-256을 넣는다.
3. `_NEXT`를 비우고 Map API를 다시 만든다.

재구축은 서로 달라야 하는 두 설정의 값이 같으면 아무것도 멈추기 전에 변수 이름을 알리고 거절한다. `_NEXT`에 지금 키와 같은 값을 둔 때도 그렇다.

### 7.5a PinVi 예약 알림 planner 키와 내부 URL (2026-11-24)

PinVi 예약 Telegram 알림은 code-server의 매분 schedule이 PinVi API의 내부 경계(`/internal/telegram/plan`,
`/plan/pending`)를 공유 키 헤더로 부르는 구조다(PinVi `docs/runbooks/telegram-notifications.md`).

- **키** `PINVI_TELEGRAM_PLANNER_KEY` — root `.env` 하나가 정본이고 compose가 `${…:-}`로 `pinvi-api`와
  `pinvi-dagster-code-server` **둘에만** 넘긴다(webserver·daemon·web·admin-bootstrap에는 없다). 비우면 꺼짐이다:
  API는 그 경로를 404로 닫고, schedule 점검은 run을 띄우지 않고, asset은 `configured: False` no-op이다. 빈 값이 기동을
  막지 않는다. 키 이름은 가림 규칙(`secret_scrub.SENSITIVE_KEY_PARTS`의 `PLANNER_KEY`)에 걸려 inspect env·실패 출력에서
  가려진다.
- **운영 알림 chat** `PINVI_TELEGRAM_ADMIN_CHAT_ID`(2026-11-29) — planner와 별개인 PinVi 운영(Admin/CPO) 알림
  (`deliver_admin_notification`, 보안 incident 등)의 받는 chat. compose가 `${…:-}`로 `pinvi-api`**에만** 넘긴다. 시스템 봇 token
  `PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`과 둘 다 있어야 보내고, 비면 PinVi가 `skipped`로 끝낸다(배선 전과 같은 꺼짐, 기동은 그대로).
  비밀이 아니다. 다섯 앱 공용 운영 콘솔 경보·수집 경보의 그룹은 따로 `KT_OPS_TELEGRAM_CHAT_ID`다(ADR-73). 적용은 pinned 재구축으로 pinvi-api 재생성(아래 ⚠️와 같다).
- **URL** `PINVI_NOTIFICATION_PLANNER_API_URL` — code-server만 읽는다(API는 읽지 않는다). 같은 target·같은 호스트·host
  network라 compose가 `http://127.0.0.1:${PINVI_API_PORT:-12801}`로 파생한다(pinvi-api `--port`와 같은 변수). root
  `.env`로 재정의하지 않는다 — PinVi `.env.example`의 `http://app-api:8000`은 PinVi 자체 compose의 bridge 서비스명이라
  여기서는 닿지 않고, 그러면 점검이 fail-open으로 매분 run을 띄워 run마다 실패한다.
- **켜기**: root `.env`에 키를 넣고 Manager 설치 → `pinvi-api`·`pinvi-dagster-code-server`를 다시 만든다(둘이 같은 값을
  가져야 한다 — code-server만 새 키를 받고 API가 옛 값이면 점검·planner가 404를 받아 매분 run이 실패한다. 반대는 no-op). schedule 켜기는 PinVi 쪽 운영 판단이다.
  ⚠️ `service-release apply-core-candidate pinvi`는 실행 중 컨테이너의 env를 보존하고 `PINVI_SOURCE_REVISION`만 바꾼다
  (`service_release_component_candidate._preserve_environment`) — 그 경로로는 키·URL이 들어가지 않는다. compose에서
  다시 만드는 경로(pinned 재구축 등)로 적용하고, 적용 뒤 두 컨테이너의 env에 이름이 있는지(값은 출력하지 않는다) 확인한다.
  `PINVI_MCP_JWT_SECRET`도 같다. 도는 `pinvi-api`에 이 이름이 없으면 `apply-core-candidate pinvi`가 바꾸기 전에 거절한다.
  이 키를 처음 넣거나 바꾸면 전에 발급한 MCP 토큰은 통하지 않는다. 필요한 토큰을 다시 발급한다. 이 키를 넘기지 않는 이전 Manager로 되돌린 동안에는
  PinVi를 재구축하지 않는다. 키 없이 떠서 서명 키가 달라진다.
  키 **회전**도 같다. 한 서비스만 다시 만드는 경로(UI 설정 편집·reset·단일 서비스 up)로 code-server만 새 키를 받으면 위의
  404 실패가 난다 — 두 서비스를 함께 다시 만든다. 값 비교가 필요하면 두 컨테이너 키의 sha256만 비교한다.
  `PINVI_TELEGRAM_PLANNER_KEY_NEXT`를 읽는 PinVi에서는 끊김 없이 바꿀 수 있다. 새 키를 여기에 넣어 `pinvi-api`를 다시 만들고,
  `PINVI_TELEGRAM_PLANNER_KEY`를 새 키로, `_NEXT`를 옛 키로 바꿔 두 서비스를 다시 만든 뒤 `_NEXT`를 비운다. 이 이름은 API만 받고, 비어 있으면 지금 키만 통한다.
- **키 강도**: PinVi는 빈 값이 아닌 어떤 키든 받고, `/internal/telegram/*`는 공개 API origin에도 걸린다. 키는 `openssl rand -hex 32`
  같은 32바이트 이상 무작위 값(`$` 없음 — compose 보간)으로 만든다. 강도를 강제하는 검증은 아직 없다(PinVi 쪽 validator가 자연스러운 자리).
- **앞단 주소** `PINVI_API_FORWARDED_ALLOW_IPS` — planner와 별개다. PinVi API가 방문자 주소(`X-Forwarded-For`)와 접속
  방식(`X-Forwarded-Proto`)을 믿을 앞단 주소를 쉼표로 적는다. 기본값 `127.0.0.1,::1`은 uvicorn 기본값과 같다. 앞단이 다른
  기기면 앞단 주소만 두는 편이 안전하다. 같은 서버의 다른 프로그램이 보낸 헤더를 믿지 않게 된다. `*`, 대역, 호스트 이름, `0.0.0.0`,
  `::ffff:` 표기처럼 한 상대의 주소가 아닌 값이나 `UVICORN_FORWARDED_ALLOW_IPS`·`--forwarded-allow-ips`가 있으면 `pinvi-api`를
  만드는 명령만 멈춘다. `pinvi-pair` 재구축은 컨테이너를 바꾸기 전에 멈추므로 같은 묶음인 Map 재구축도 함께 막힌다. 앞단은 접속한 쪽의 주소를 `X-Forwarded-For` 끝에
  덧붙이거나 새로 써야 한다. 받은 값을 그대로 넘기는 앞단은 넣지 않는다. 위 ⚠️와 같이 compose에서 `pinvi-api`를 다시 만들어야
  적용된다. `apply-core-candidate`로는 이 값을 넣는 것도 지우는 것도 적용되지 않으므로, 다시 만든 뒤 컨테이너의
  `FORWARDED_ALLOW_IPS`를 확인한다. 되돌리려면 값을 지우고 다시 만든다. 켠 뒤에는 앱이 보는 접속 주소가 앞단이 아니라 방문자가 되므로, PinVi의
  `PINVI_GEOFENCE_TRUSTED_PROXY_CIDRS`에 앞단 주소를 넣는 방법은 함께 쓸 수 없다.
- 결박: `backend/tests/test_pinvi_etl_env_wiring.py`(두 서비스 수신·빈 값·URL == `--port`·registry `connection`·`.env`
  재정의 무시), `backend/tests/test_secret_scrub.py`(compose `*KEY` 이름 전부가 가림 규칙에 걸리는지).

### 7.5b PinVi 메일(Resend) 발신 주소·webhook·링크 origin (2026-11-25)

PinVi 메일(회원가입 인증·비밀번호 재설정·여행 초대)은 `pinvi-api`의 outbox worker(FastAPI lifespan)만 Resend REST로 보낸다.
PinVi ETL `pinvi_email_outbox`는 `app.email_queue` 집계만 한다. 그래서 아래 이름은 모두 `pinvi-api`**에만** 간다.

- 2026-11-08 n150에서 `trip_invite` 7통이 Resend 403으로 전부 실패했다(PinVi #720). compose가 `PINVI_RESEND_API_KEY`만 넘겨
  PinVi가 개발용 기본 발신 주소 `Pinvi <noreply@send.pinvi.local>`으로 보냈다(`.local`은 Resend가 검증할 수 없다). 같은 읽기 전용
  확인에서 `PINVI_WEB_BASE_URL`도 넘기지 않아 메일 링크가 PinVi 앱 기본값 `http://localhost:12805`를 가리켰다.
- `PINVI_RESEND_API_KEY`(비밀, 종전부터) — 비면 PinVi 콘솔 모드(발송 안 함).
- `PINVI_RESEND_FROM_EMAIL`(비밀 아님) — Resend에서 verified인 도메인의 주소. `${…:-}`라 비면 빈 문자열이 가고, PinVi
  (#720 PR 이후)가 빈 값을 기본값으로 읽는다 — 기동을 막지 않지만 발송은 403이다. PinVi는 staging/production 기동 시 기본값·
  예약/사설 도메인이면 `pinvi.email.config_warning`을 남기고, 403·422 같은 영구 거절은 재시도 없이 바로 failed로 닫는다.
- `PINVI_RESEND_WEBHOOK_SECRET`(비밀, `SECRET` 가림 조각) — delivery webhook(`/webhooks/resend`) Svix secret. 비면 webhook만
  503으로 닫히고 기동은 그대로다.
- `PINVI_WEB_BASE_URL`(비밀 아님) — 메일 링크·OAuth 복귀·공유 링크의 web origin. compose 기본값은 PinVi 앱 기본값과 같은
  `http://localhost:12805`라 배선만으로 동작은 바뀌지 않는다. 수신자가 여는 공개 origin을 root `.env`에 둔다. 이 값은 PinVi
  관리자 `/admin/system`의 `pinvi_web` 점검 대상이기도 하다 — 공개 origin으로 바꾸면 그 점검도 공개 origin으로 나가므로 n150에서
  그 origin이 닿지 않으면(hairpin NAT·접근 제어) web이 degraded로 보인다.
- **켜기**: root `.env`에 값 → Manager 설치 → compose에서 `pinvi-api`를 다시 만드는 경로로 적용(7.5a와 같은 이유로
  `service-release apply-core-candidate pinvi`는 실행 중 env를 보존하므로 새 이름이 들어가지 않는다) → 컨테이너 env에 이름이
  있는지(값은 출력하지 않는다)와 기동 로그에 `pinvi.email.config_warning`이 없는지 확인.
  - **env와 PinVi 이미지는 한 번의 재생성으로 함께** 적용한다. PinVi #801 이후 Resend 401·403은 맞은 메일 1통만 바로 failed로 닫고
    프로세스 단위로 900초 발송을 멈춘다(정지가 풀릴 때마다 1통씩 더 failed). 나머지는 pending으로 남아 설정을 고친 재생성 뒤 그대로
    나가고, failed로 닫힌 메일은 관리자 재발송 대상이다(재발송 때 링크는 현재 origin으로 다시 만들어진다).
  - compose 재생성은 메일 env만이 아니라 candidate 경로가 보존해 온 실행 중 env와 root `.env`의 차이 **전부**를 함께 적용한다.
    재생성 전에 실행 중 컨테이너와 렌더 결과(`docker compose config pinvi-api`)의 env 이름 집합과 값 sha256을 비교해 메일 env 밖의
    차이가 없는지(있으면 그 차이가 의도인지 — 7.5a의 planner 키처럼 다른 서비스와 짝인 값) 확인하고, 이미지가 의도한 PinVi
    리비전인지(`PINVI_API_IMAGE`) 확인한다.
- 결박: `backend/tests/test_pinvi_resend_env_wiring.py`(렌더된 compose에서 값 도달·빈 값·web origin 기본값·pinvi-api 외 비수신·
  key·secret 가림·`.env.example` 빈 자리).

### 7.5c PinVi Google 회원가입·로그인 OAuth (2026-11-27)

PinVi web 로그인 화면은 `GET /auth/oauth/providers`가 `enabled: true`라고 답한 provider 버튼만 보인다. PinVi는 client id와
secret이 **둘 다** 있어야 google을 켠다(`provider_configured`). OAuth start·callback(과 모바일 Google start)은 모두 `pinvi-api`
라우터라 아래 이름은 `pinvi-api`**에만** 간다.

- 2026-11-27 n150: root `.env`에 세 값이 있는데도 `pinvi-api-latest` env에 이름이 하나도 없어 Google 버튼이 사라졌다. PinVi 자체
  compose(`infra/docker-compose.app.yml`, PinVi #467)는 넘겼지만, 배포가 이 compose로 옮겨 올 때 빠졌다.
- `PINVI_GOOGLE_OAUTH_CLIENT_ID`(비밀 아님) — authorize URL에 실려 브라우저로 가는 공개 식별자라 가리지 않는다(어느 OAuth
  client가 실렸는지 진단할 수 있어야 한다).
- `PINVI_GOOGLE_OAUTH_CLIENT_SECRET`(비밀, `SECRET` 가림 조각).
- `PINVI_OAUTH_CALLBACK_BASE_URL`(비밀 아님) — redirect_uri는 `<이 값>/auth/oauth/<provider>/callback`이다. PinVi API는 라우터를
  `/api/v1` prefix 없이 origin 루트에 달므로 base에도 `/api/v1`를 붙이지 않는다. 브라우저가 여는 공개 **API** origin
  (`https://pinvi-api.<도메인>`, 끝 `/` 없이)이어야 하고, Google Cloud 콘솔 OAuth client의 "승인된 리디렉션 URI"에
  `https://pinvi-api.<도메인>/auth/oauth/google/callback`이 글자까지 같게 등록돼 있어야 한다(다르면 Google이
  `redirect_uri_mismatch`로 막는다). 끝 `/`를 붙이지 않는다 — PinVi가 지우지 않아 `//auth/...`가 된다.
- **callback host = web이 부르는 API host.** callback은 세션 쿠키(`pinvi_access`·`pinvi_refresh`, Domain 없음, production
  `Secure`·`SameSite=Lax`)를 **callback host에만** 심고 `PINVI_WEB_BASE_URL`(7.5b)로 303한다. web은 이미지에 구워진
  `NEXT_PUBLIC_PINVI_API_URL`(root `PINVI_PUBLIC_API_URL`)로 API를 직접 부르므로, 두 origin이 글자까지 같아야 이메일 로그인과
  같은 쿠키가 실린다. 다르면 Google 동의까지 성공하고도 web에서는 로그아웃 상태다. 그래서 compose는 callback을 비우면
  `PINVI_PUBLIC_API_URL`(그것도 비면 web과 같은 fallback `http://127.0.0.1:12801`)을 쓴다 — **root `.env`에서 비워 두는 것이
  권장**이고, 재정의하면 같은 값을 적는다. API의 CORS(`PINVI_CORS_ALLOWED_ORIGINS`)에는 공개 web origin이 있어야 한다(start는
  web에서 부르는 POST다).
- Naver·Kakao 로그인(`PINVI_NAVER_OAUTH_CLIENT_ID/SECRET`, `PINVI_KAKAO_OAUTH_REST_API_KEY/CLIENT_SECRET`)은 아직 배선하지 않았다.
  Kakao REST key는 Kakao Local 장소 검색도 켜므로 키를 받을 때 그 영향과 함께 따로 넣는다.
- **켜기**: root `.env`에 값 → Manager 설치 → pinned 재구축으로 `pinvi-api`를 다시 만든다(7.5a와 같은 이유로
  `service-release apply-core-candidate pinvi`는 실행 중 env를 보존해 새 이름이 들어가지 않는다). 재생성 전에 7.5b처럼 실행 중
  env와 렌더 결과의 이름 집합·값 sha256을 비교해 OAuth 세 이름 밖의 차이가 없는지 본다. 비밀이 아닌 두 값
  (`PINVI_OAUTH_CALLBACK_BASE_URL`을 재정의했다면 그 값, `PINVI_PUBLIC_API_URL`)이 같은 origin이고 끝 `/`가 없는지도 본다
  (callback을 비우면 `PINVI_PUBLIC_API_URL`이 그대로 base가 되므로 끝 `/` 금지는 그 값에도 걸린다).
  뒤에 `/auth/oauth/providers`의 google `enabled: true`와, `POST /auth/oauth/google/start`(body `{"mode":"login","return_to":"/"}`)가
  주는 authorize URL의 `redirect_uri`를 확인한다. start는 호출마다 운영 DB에 OAuth state 행 1개(TTL 600초)를 만들고 OAuth rate
  limit 버킷을 쓰므로 한 번만 부른다. 실제 Google 로그인은 사람이 한다 — Google 콘솔의 OAuth 동의 화면이 "테스트" 상태면 등록된
  테스트 사용자만 로그인되므로 게시 상태도 소유자가 확인한다.
- 결박: `backend/tests/test_pinvi_google_oauth_env_wiring.py`(렌더된 compose에서 값 도달·빈 값·callback이 `PINVI_PUBLIC_API_URL`을
  따름과 web의 같은 원천·fallback·명시 재정의·pinvi-api 외 비수신·가림 규칙(secret만)·`.env.example` 빈 자리).

### 7.5d 서비스별 지도 인증 전환

지도 인증은 각 앱 저장소의 Compose 서비스 `backend`에서만 실행한다.
Manager 루트 `.env`, PinVi, 웹, 게이트웨이, Dagster, 이미지 빌드에는 새 입력을 넣지 않는다.
PinVi 자체 DB·JWT·Google 로그인과 기존 콜백은 그대로 유지한다.

| API | 입력 예시 | 전용 로그인 역할과 DB | Google 승인 리디렉션 URI |
|---|---|---|---|
| Transport (Fuel·EV·Fuel Android) | [Transport](../deploy/map-auth/transport.env.example) | `fuel_ev_auth` | `https://fuel-api.DOMAIN/auth/oauth/google/callback` |
| Forest | [Forest](../deploy/map-auth/forest.env.example) | `forest_auth` | `https://fr-api.DOMAIN/auth/oauth/google/callback` |

`DOMAIN`은 각 앱의 실제 공개 기본 도메인으로 치환한다. 스킴·경로·끝 슬래시를 넣지 않는다.
기본 도메인을 쓰면 환경변수는 생략한다. EV도 Fuel 콜백을 사용하며 Android 복귀 주소는
`digitie-fuel://oauth`다. 앱별 Google 웹 클라이언트에 정확한 HTTPS 주소를 등록한다.

#### 준비와 검사

1. 기존 인증 DB가 있으면 사용자·세션을 보존하고 스키마 호환성과 백업·복원 가능 여부를 확인한다.
   신규 DB는 Common의 지도 인증 공통 SQL과 해당 버전 절차로 구성한다. 일반 앱 DB 초기화 작업이나
   PinVi 백업에 포함된다고 가정하지 않는다. 각 API에서 자기 DB만 연결되는지 확인한다.
2. 각 호스트에서 해당 예시만 별도의 보호 파일로 복사한다(저장소 밖, 권한 0600).
   서비스 접두사 뒤의 `DATABASE_URL`에는 전용 역할과 DB의 전체 `postgresql+asyncpg` URL을 쓴다.
   암호의 예약 문자는 퍼센트 인코딩하고 값은 작은따옴표로 감싼다.
   `GOOGLE_CLIENT_ID`와 `GOOGLE_CLIENT_SECRET`은 해당 클라이언트의 쌍으로 설정한다.
   `PKCE_SECRET`은 서비스마다 독립적인 난수 32자 이상으로 만들고 같은 API의 모든 복제본에서 유지한다.
   교체 중에는 진행 중인 OAuth 요청을 마무리하거나 다시 시작한다.
3. 앱별 기존 Compose 명령에 전용 파일을 마지막 `--env-file`로 추가한다. 셸에 남은 같은 이름의 변수가
   파일보다 우선하므로 제거한다. 다음은 앱 저장소에서 shared 구성을 확인하는 예다.
   `GROUP`은 `transport` 또는 `forest`, `MANAGER`는 Manager 체크아웃 경로다.
   실제 기동 파일 조합과 환경 파일 순서를 동일하게 맞춘다.

```bash
set -o pipefail
docker compose --env-file "$APP_ENV" --env-file "$AUTH_ENV" \
  -f docker-compose.yml -f docker-compose.shared.yml --profile '*' config --format json 2>/dev/null | \
  python3 "$MANAGER/scripts/check_map_auth.py" "$GROUP"
```

검사기는 필수 입력, 역할·DB 이름, 다른 서비스로의 중복 전달을 검사한다. DB 연결과 Google 등록은 별도로 확인한다.
원본 config·inspect 결과를 출력하거나 저장하지 않는다. 미설정 시 해당 인증 경로만 503을 반환해야 한다.

#### 전환과 복귀

1. 구버전 PinVi와 기존 두 DSN을 유지한 채 새 API를 먼저 준비한다. 게이트웨이에서
   `/map-auth/{client}`와 Google 콜백을 해당 API로 보내고 요청 횟수를 제한한다.
   쿼리·쿠키·인증 헤더는 로그에서 제외한다. 기존 경로와 새 경로 사이에 진행 중인 OAuth 요청을 섞지 않는다.
2. 웹과 Android를 전환해 기존 세션 유지, 웹 쿠키·Origin 검사, Android Bearer와 복귀,
   Fuel·EV 사용자 공유와 자격 분리, Forest 격리, 로그아웃을 확인한다.
   이전 PinVi 경로를 호출하는 구버전 앱이 남아 있으면 제거 단계를 보류한다.
3. 구버전 의존이 사라진 뒤 지도 인증이 제거된 PinVi와 이 Manager 구성을 함께 적용한다.
   `PINVI_FUEL_EV_AUTH_DATABASE_URL`과 `PINVI_FOREST_AUTH_DATABASE_URL`을 기존 환경에서 제거하고
   승인된 고정 버전 재구축으로 API를 재생성한다. `service-release apply-core-candidate pinvi`는
   실행 중인 환경을 보존하므로 이것만으로는 제거되지 않는다. 키 부재와 PinVi 자체 로그인 유지를 확인한다.
4. 복귀가 필요하면 이전 Manager 구성과 보호된 두 DSN, 호환되는 PinVi 버전을 먼저 복원해 재생성한다.
   기존 인증 경로를 확인한 후 트래픽과 클라이언트를 되돌린다. 사용자·세션 DB를 초기화하지 않는다.

### 7.6 T-VN-M01 manual Feature 생성 credential

manual Feature 생성은 특정 provider나 PinVi 전용 기능이 아니다. Manager `.env`의
`KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN` 원문과 그 SHA-256인
`KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256`을 함께 provision한다. 두 값은
32자 이상 원문·소문자 64자리 digest여야 하고, Manager가 원문에서 digest를 다시 계산해
불일치·부분 설정을 모두 fail-close한다.

- Map API에는 digest만 `KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256`로 전달한다.
  API image나 API environment에는 원문을 넣지 않는다.
- Map UI에는 server-only BFF가 사용하는 원문만 `KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN`으로
  전달한다. `NEXT_PUBLIC_*`, build argument, PinVi·Dagster·Geo 컨테이너에는 전달하지 않는다.
- 두 값은 기존 C6c ops/service/cursor credential과 분리한다. 실제 값은 gitignore된 `.env` 또는
  승인된 secret env에만 저장하고, 로그·receipt·문서에는 값이나 digest를 남기지 않는다.
- Manager는 API service·ops·cursor·metrics·Geo·UI 인증·curation·cache-target digest와의
  재사용도 DB reset 전에 거부한다. API가 kill-switch를 `false`로 둔 사전 provision 단계라도
  production profile에서는 digest를 요구한다. 기본 flag는
  `KOR_TRAVEL_MAP_API_ADMIN_MANUAL_FEATURE_CREATE_ENABLED=false`이며, paired live gate와
  승인된 cutover에서만 `true`로 바꾼다. 따라서 새 Map image가 M01 route를 아직 열지 않은
  동안에도 배선·credential 재사용 drift를 먼저 발견한다.

Map UI runtime 인증의 `KOR_TRAVEL_MAP_UI_ADMIN_USERNAME`,
`KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH`, `KOR_TRAVEL_MAP_UI_SESSION_SECRET`은 기본값 없는 `:?`
보간으로 Map UI의 정확한 Env path에만 전달한다. PBKDF2 반복 수는 100,000 이상, session secret은 32자
이상이며 Python `str.isspace()`가 인식하는 모든 Unicode 공백 문자를 포함할 수 없다. Map UI는
`env_file`을 사용할 수 없다. username은 confidential 값이 아닌 identity라 다른 서비스의 일반 scalar와
같거나 그 일부여도 허용하지만, Map UI의 exact wiring/runtime equality와 Map UI 밖 username 환경변수 이름
금지는 유지한다.

#### 관리 화면의 프록시 단 수

앱이 로그인한 사람의 접속 주소를 정할 때 쓰는 앞단 프록시의 단 수(`0`~`16`)다. 해석은 공용 `@kor-travel/ui/admin-request`의
`parseTrustedProxyHops`가 한다. 이름은 `<앱 접두>UI_TRUSTED_PROXY_HOPS`로 통일하는 중이고, 모든 앱이 새 이름을 읽을 때까지 옛 이름도 함께 넘긴다.

| 앱 | 컨테이너가 받는 이름 | 옛 이름 | 값을 두는 곳 |
|---|---|---|---|
| Map | `KOR_TRAVEL_MAP_UI_TRUSTED_PROXY_HOPS` | `KOR_TRAVEL_MAP_UI_TRUST_PROXY_HEADERS` | root `.env`의 같은 이름 |
| Concierge | `KTC_UI_TRUSTED_PROXY_HOPS` | `KTC_UI_TRUST_FORWARDED_IPS` | root `.env`의 `KOR_TRAVEL_CONCIERGE_UI_…` |
| Weather | `WEATHER_UI_TRUSTED_PROXY_HOPS` | `WEATHER_UI_TRUST_PROXY` | root `.env`의 같은 이름 |
| PinVi | `PINVI_ADMIN_UI_TRUSTED_PROXY_HOPS` | 없음 | root `.env`의 같은 이름 |
| Geo | `KTG_UI_TRUSTED_PROXY_HOPS` | 없음 | `KOR_TRAVEL_GEO_UI_ENV_FILE`이 가리키는 파일. compose에는 적지 않는다 |
| Transport, Forest | `<앱>_UI_TRUSTED_PROXY_HOPS` | `<앱>_UI_TRUST_PROXY` | 각 앱 저장소의 compose와 env 파일 |

- 앱은 새 이름이 비었을 때만 옛 이름을 읽는다. 새 이름이 `0`이면 `0`이 이긴다. 그래서 compose의 기본값은 `0`이 아니라 빈 값이다.
- 새 이름에 값을 넣기 전에 그 앱의 배포 이미지가 새 이름을 읽는지 본다. 읽지 않는 이미지는 옛 이름만 쓴다.
- 이미지 후보 배포(`apply-*-candidate`)는 실행 중인 컨테이너의 환경을 그대로 옮긴다. 값을 바꾼 뒤에는 `service-release recreate`로 그 관리 화면을 다시 만든다.
  Concierge는 `activate-concierge`를 쓴다.
- 관리 화면에 프록시로만 접속할 수 있는지 확인하기 전에는 0보다 크게 두지 않는다. 배포하면서 값을 함께 바꾸지 않는다.
- Weather는 운영 호스트의 Compose가 따로 있다. `deploy/ui-proxy-hops/odroid-host-compose.weather.patch`를
  [ui-password.md §3.1](ui-password.md#31-weather-odroid)과 같은 방법으로 적용한다(백업, `--dry-run`, 적용).

### 7.7 pinned runtime 배포 (ADR-51 마이그레이션 전진)

새 Map·PinVi generation을 배포하는 mutation은 격리된 `rehearsal/rebuildable` 환경의 다음 명령 하나다.

```bash
sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl \
  pinvi-pair rebuild-pinned --confirm
```

이 명령은 tracked Map·PinVi exact source pin과 Map paired candidate로 일곱 runtime image와 세 schema
head를 먼저 attest한다. Map API·Dagster는 Map sealed builder가 같은 commit/tree에서 만든 exact image ID를
쓰고, Manager는 Map UI와 PinVi API·Web·Dagster 네 image만 build한다. candidate가 준비되기 전에는 DB를
건드리지 않는다.

재구축의 외부 사전검사는 n150 로컬의 RustFS·Concierge readiness와 함께 Geo를 검사한다. Geo는
Odroid에 있으므로 로컬 Compose service 상태를 요구하지 않는다. frozen Compose에 포함된 active Map API·Map UI
BFF·Dagster code server·PinVi API origin이 각 consumer target의 host에서 registry R2가 계산한
Geo `consumer_origin`과 일치해야 한다. 따라서 Manager host가 n150에서 Odroid로 옮겨져도 같은 Geo endpoint를 검사하고,
소비자 설정이 함께 잘못된 주소로 바뀌는 경우도 차단한다. 호스트가 나뉘면 소비자별 유효 주소가 다를 수 있으므로
readiness 요청은 Manager 자신의 host를 기준으로 계산한 R2 origin으로 보낸다. retired
`legacy-dagster` webserver·daemon은 frozen 구성에서 제외된다. 이 주소의
`/v1/readyz`에 redirect 없이 GET을 보내고, 전체 요청을 4초로 제한해 최대 4 KiB JSON 본문에서
`ready: true`를 확인한다. 압축 응답은 거부해 본문 한도를 압축 해제 전에도 적용한다. 이 readiness는
DB와 연결 pool을 포함하며, 생존만 확인하는 `/v1/healthz`와 구분한다. 검사가 실패하면 source
materialization이나 빌드 전에 중단하며 DB와 실행 중인 컨테이너는 건드리지 않는다.

DB는 배포를 넘어 보존된다. 영속 기록은 state root의 `deploy-status.json`(`in_progress`/`committed`)
하나다. 같은 pair·image·DB identity·head면 빌드·migration·정지 없이 수렴만 한다(`outcome: converged`).
새 pair는 `in_progress`를 쓴 뒤 없는 DB만 만들고, Map application schema·Dagster storage·PinVi admin
bootstrap one-shot을 멱등으로 돌려 각 head를 Manager가 DB에서 직접 읽어 candidate와 대조한다. 전 서비스
readiness·image·secret isolation과 C6c smoke가 통과하면 `committed`를 쓴다
(`outcome: deployed`). 실패하면 runtime을 멈추고 상태를 `in_progress`로 남기며, 다음 실행이 처음부터
다시 돈다. DB를 지우는 길은 `--restart --reason "..."` 하나이고, 백업 복원처럼 비파괴로 바뀐 DB는
`--adopt-live-databases --reason "..."`로 새 기준으로 받아들인다. 순서 전체는
[`prod-deployment.md` §8.1](prod-deployment.md)에 있다.

배포가 끝나면 PinVi의 관리자와 일반 사용자 로그인을 비밀번호 없이 확인하고 결과를 `warnings`에 적는다. 틀린 로그인이 통과하면 종료 코드가 3이다.
그때도 배포는 끝났고 `committed`다.

재구축한 PinVi는 `pinvi-pair rollback-pinvi`로 바로 앞 이미지로 되돌릴 수 있다. DB는 그대로 두며, 새 이미지가 이전 버전과의 호환을 선언했을 때만 한다
([ui-password.md 3.7](ui-password.md)). 선언한 이전 버전이 떠 있지 않으면 재구축이 바꾸기 전에 멈춘다. 되돌릴 이미지는 state root의 `pinvi-rollback.json`에 적고, 다음 재구축이 이 기록을 바꿀 때까지 이미지 정리에서
제외한다.

n150에서는 이 명령을 root launcher로 한 번 돌린다(전역 mutation lock·원장 claim·root 0600 결과).

```bash
sudo /opt/kor-travel-docker-manager/scripts/run-pinned-rebuild-once SHA OUT \
  [--prebuilt-only | --adopt-live-databases REASON] [--accept-no-rollback REASON]
```

- 옵션은 이 순서로만 받는다. launcher는 `ktdctl … --json` 뒤에 그대로 붙이고, `--adopt-live-databases REASON`만
  `--adopt-live-databases --reason REASON`으로 바꾼다. `--accept-no-rollback`은 [ui-password.md 3.7](ui-password.md)을 본다.
- REASON은 한 줄, 1~200자의 printable 문자이고 공백만이 아니며 `-`로 시작하지 않는다(CLI 규칙과 같다).
  lock·claim·출력 디렉터리보다 **먼저**
  검증한다 — 거부된 사유는 원장에 아무것도 남기지 않는다.
- `--restart`는 launcher로 넘길 수 없다. 세 DB를 지우는 유일한 길이라 `ktdctl`을 직접, 일부러 부를 때만 탄다.

재구축의 tenant 울타리(M1). 모두 이름 목록 없이 frozen 계약과 live 상태에서 유도한다.

- **R2 소유자**: instance admin은 어떤 drop의 허용 소유자도 아니다. Map drop 소유자는 Map 쌍 밖의 DB를 소유하지
  않아야 한다(live `pg_database.datdba`). Dagster metadata role의 password 회전은 그 role이 DB도, `pg_shdepend`
  행도 소유하지 않을 때만 한다 — 무언가를 소유한 login은 남은 role이 아니다. C6c는
  `KOR_TRAVEL_MAP_DAGSTER_METADATA_USER == KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB`를 재구축 전에 요구한다(Map
  bootstrap의 같은 규칙은 DB 초기화 뒤에야 돈다).
  - `--restart`는 이 판정(이름·허용 소유자·배타성)을 Map·PinVi를 멈추기 **전에** 읽기만으로 한 번 돌리고
    (`require_databases_resettable`), drop 직전에 같은 판정을 다시 돌린다(결박). 거부가 pair를 내린 채 남기지 않는다.
  - **남은 위험(받아들임, ADR-53 받아들인 위험에 옮겼다).** 이 울타리는 env 이름을 live 소유 관계로 좁힐 뿐, Manager가 기록한
    identity에 결박하지 않는다. (1) 자기 이름의 DB **하나만** 소유한 다른 tenant login(Map의
    `<x>_dagster` 모양)은 metadata user·Dagster DB 이름으로 일관되게 박히면 배타성 검사를 지나고, 그 상태에서
    `--restart`는 그 DB를 지운다. 2026-09-28 공용 instance에는 그런 login이 없다(모든 login이 `*_app`이고 자기
    이름의 DB가 없다). (2) PinVi drop 소유자에는 배타성을 걸지 않으므로, `PINVI_POSTGRES_DB`·`PINVI_APP_DB_USER`를
    다른 tenant의 DB·login으로 박은 `--restart`는 그 DB를 지우고 다시 만든다(M1 이전부터 있던 위험). 둘 다
    `--restart`만의 위험이고, launcher는 `--restart`를 넘기지 않는다. (3) (1)의 모양이면 adopt와 기록된 DB
    identity가 없는 배포(첫 배포 등)의 R4도 그 DB를 Map Dagster DB로 읽어 PUBLIC CONNECT를 걷는다(그 밖은 바꾸지
    않는다). 같은 pair 수렴과 기록이 있는 일반 배포는 `deploy-status.json`의 DB identity가 live와 같을 때만 R4에
    닿으므로 이 경로가 없다.
- **이름**: `postgres`·`template*`은 drop뿐 아니라 수렴(ensure)·DB 생성·격리 경로에서도 거부한다.
- **instance(ADR-53)**: 두 DB(Map application·PinVi)의 instance는 이름이 아니라 DSN 포트에서 유도한다 — Map은
  `KOR_TRAVEL_MAP_PG_DSN`, PinVi는 `pinvi-api`의 resolved `PINVI_DATABASE_URL`. 옛 Map Dagster metadata DB는
  재구축이 다루지 않는다(platform-topology.md §7 "4단계 — 옛 메타DB 퇴역": 만들지도, 읽지도, migrate하지도,
  `--restart`로 지우지도 않는다). 그 포트를 `-p`로 듣는
  PostgreSQL 서버 서비스가 정확히 하나여야 한다. 재구축은 그 instance를 `compose ps`로만 본다(running·healthy·
  컨테이너 이름) — 띄우지도, 다시 만들지도 않는다. 멈춰 있으면 거부하고 아무것도 바꾸지 않는다.
- **S1 bootstrap(ADR-53)**: Map fresh bootstrap은 그 instance의 admin으로 돈다. bootstrap이 돌 때(앱 DB가 없거나
  bootstrap 전이거나 `--restart`) Map·PinVi를 멈추기 **전에** 읽기만으로 판정한다(`require_map_bootstrap_admin_ready`):
  admin이 superuser, database 0에 role 0·admin·`ktm_%` role setting 없음, `postgis`·`pg_prewarm` 있음, admin
  password(그 instance의 secret이 가리키는 `.env` 변수)가 32–256자 URI-unreserved이고 Map service·metadata
  password와 다르며, admin의 **살아있는** SCRAM-SHA-256 verifier에 맞음(socket으로 `pg_authid`를 읽어 프로세스
  안에서 비교 — 평상시에 그 password로 TCP 인증하는 것이 없어 회전·편집 drift가 창에서야 드러나기 때문이다).
  one-shot은 `-e
  KOR_TRAVEL_MAP_POSTGRES_USER=<admin> -e KTDM_MAP_BOOTSTRAP_PGPORT=<port>`를 받고 password는 instance secret
  file에서 스스로 읽어 DSN을 셸 안에서 만든다 — argv·Map 런타임에 password가 없다. 단 Map 스크립트가 DSN을
  `psql` 인자로 넘기므로 bootstrap 동안 호스트 프로세스 표에는 보인다. n150의 `/proc`은 `hidepid` 없이 붙어
  있어 root만이 아니라 **호스트 PID namespace의 모든 프로세스**(권한 없는 시스템 daemon 포함)가 읽는다 —
  후속은 `/proc` `hidepid=2`(모니터링용 gid 포함)와 Map의 `PGPASSFILE`이다. one-shot의 이미지는 digest로,
  env 키는 계약표 행으로, mount는 `config/docker-targets.yml`의 `compose_binds`로 C6c가 고정한다.
- **R3 chokepoint**: 재구축의 모든 compose 호출은 `_run_pinned_runtime_rebuild_compose`를 지난다. 서비스를 명시하지
  않은 mutation은 거부하고, compose가 **실제로 닿는** 서비스 가운데 PostgreSQL 서버(declared ∪ witnessed)가 있으면
  거부한다(M1까지의 예외 — Map 전용 instance — 는 ADR-53으로 사라져 울타리가 절대다). 닿는 서비스는 명시 식별자에, 의존성으로 번지는 명령(`create`·`start`·`restart`·`scale`·
  `watch`·`up`·`run`)이 `--no-deps` 없이 오면 frozen resolved 문서의 `depends_on` closure를 더한 것이다 — `create`는
  그 플래그가 없고 drift된 의존 PostgreSQL을 다시 만든다(n150 Compose v5.2.0). 이름 없는 컨테이너를 지우는
  `--remove-orphans`와, 서비스 목록·`depends_on`을 읽을 수 없는 문서도 거부한다(분류 못 하면 통과가 아니다).
  `--no-deps`·`--remove-orphans`는 compose가 **플래그로 읽은** 것만 센다(R3와 `up`·`run`의 `--no-deps` 요구 둘 다).
  `run SERVICE` 뒤는 컨테이너 argv이고 `-e --no-deps`의 뒤쪽은 옵션 값이다 — 거기 있는 같은 글자로는 compose가
  의존성을 끌어온다.
- **R4 격리·연결 상한**: 배포(bootstrap 뒤, Map API 기동 전)와 같은 pair 수렴(`up` 전)마다 두 Map DB에서 PUBLIC
  CONNECT를 걷고, app DB에 `KOR_TRAVEL_MAP_PG_DSN` login의 CONNECT와
  `CONNECTION LIMIT floor(0.57 × (max_connections − superuser_reserved − reserved))`(live)를 건 뒤 읽어서 확인한다.
  CONNECT 가능한 non-superuser login은 app DB에서 그 login 하나, Dagster DB에서 metadata user 하나여야 한다.
  superuser는 상한을 받지 않는다. PinVi DB는 건드리지 않는다.
  - 전부 **한 transaction**이다. 바꾸기 전에 live 그래프에 결박한다: app DB 소유자가 `ktm_feature_schema_owner`,
    login은 LOGIN·non-superuser이고 그 소유자의 member(Map bootstrap이 service login에 schema owner를
    `INHERIT FALSE`로 준다), Dagster DB 소유자가 metadata user이고 그 user는 다른 DB를 소유하지 않는다. read-back도
    같은 transaction 안이라, 어느 쪽이 거부해도 GRANT·REVOKE·상한이 함께 롤백된다.
  - 배포(새 pair·adopt)는 R4 전에 런타임을 멈추고 Map schema를 올린다. 그래서 넘겨받은(schema owner 소유) app DB와
    이미 있는 Dagster DB면 **멈추기 전에** 같은 전제 블록을 `READ ONLY` transaction으로 먼저 돌린다
    (`require_map_databases_isolatable`, label `Map database isolation preflight`). 전체 경로는 그 둘의 소유자와
    login membership을 R4 전에 바꾸지 않는다(role bootstrap은 fresh DB에서만, Dagster init은 DB가 없을 때만 돈다).
    없거나 bootstrap 전인 DB는 만든 뒤 transaction 안에서만 판정한다. 같은 pair 수렴은 R4를 `up` 전에 걸고 아무것도
    멈추지 않으므로 preflight가 없다.
  - app DB의 명시 CONNECT 가운데 소유자·login 밖의 것(옛 login, 손으로 준 grant)은 걷는다 — 거부가 아니라
    수렴이다. Dagster DB는 소유자 이름으로만 결박되므로 PUBLIC만 걷고, 남은 명시 grantee는 거부로 드러난다.
  - REVOKE CONNECT는 **연결할 때만** 검사된다. 공용 instance에서 app DB는 createdb부터 R4까지(bootstrap·alembic·
    Dagster init, 몇 분) PUBLIC CONNECT다 — Map fresh bootstrap이 `datacl IS NULL`을 요구하므로 먼저 닫을 수 없다.
    그래서 read-back이 통과한 뒤 같은 transaction의 끝에서 두 Map DB에 붙어 있지만 이제 CONNECT가 없는 client
    세션을 끝낸다(`pg_terminate_backend`, 판정은 방금 바꾼 ACL의 `has_database_privilege` — Map login·metadata
    user·superuser는 남는다). Dagster DB는 init이 `createdb` 직후 PUBLIC CONNECT를 닫는다(ADR-53 M2).
  - C6c는 `KOR_TRAVEL_MAP_PG_DSN`을 형제 DSN처럼 결박한다(`postgresql+asyncpg`, `127.0.0.1`, Dagster URL과 같은
    포트, Map app DB). ADR-53(M2)부터 그 포트는 resolved 문서에서 **정확히 하나의** PostgreSQL 서버의 `-p`여야 하고
    (instance는 이름이 아니라 포트에서 유도한다), login은 metadata user·그 instance의 admin이 아니어야 한다. login
    이름은 고정하지 않는다 — 그것이 Map의 login인지는 R4가 live role 그래프로 본다.
  - **관찰(M1 설치 뒤)**: 첫 같은 pair 수렴이 12700에 상한 38을 건다(`max_connections` 100 − superuser 예약 3 − 예약
    0 = 97). 12700에는 지킬 다른 tenant가 없고, Map의 최악(Dagster `max_concurrent_runs` 10, 엔진마다 풀 5 + overflow
    10)은 38보다 크다. 평시 `ktm_feature_service` 세션은 9~11이다. 다음 무거운 Dagster 창까지 Map PostgreSQL 로그의
    `too many connections for database "kor_travel_map"`과 `pg_stat_database.numbackends`(`kor_travel_map`)를 본다.
    걸리면 아래 되돌리기의 `CONNECTION LIMIT -1`로 풀고 — 다음 수렴·배포가 다시 걸므로 그 전에 — M2 전에 소유자와
    비율(`map_application_connection_cap`의 0.57 — 2026-10-23 0.4에서 상향, 소유자 결정 D5)을 다시 정한다.

**R2 거부 — admin 소유 Map DB가 있어 배포가 멈출 때.** 반쯤 만든(instance admin 소유) Map DB는 `--restart`도
지우지 않는다(fail-closed). `--restart`의 R2 거부는 Map·PinVi를 멈추기 **전에** 난다(읽기 전용 preflight) — 예를
들어 12700에서는 `ktm_feature_schema_owner`가 잔재 `ktm_40b`·`ktm_gcverify`도 소유하므로 `--restart`가
`outside the Map pair`로 거부되지만 pair는 떠 있는 그대로다. 울타리를 넓히지 말고 다음 순서로 한다.

1. 먼저 `--restart`가 아닌 **일반 또는 adopt** launcher를 돌린다. 수렴 경로가 bootstrap 전 DB에 fresh
   bootstrap을 다시 돌린다.
2. bootstrap이 fresh가 아니라고 거부하면 그 instance에서 `datname`이 Map 이름이고 소유자가 instance admin인지,
   `SELECT count(*) FROM pg_stat_activity WHERE datname = '<Map DB>'`가 0인지 본다. 스키마가 Map bootstrap이 만드는
   집합(정본은 Map `docker/postgres-role-bootstrap.sh`의 `CREATE SCHEMA … AUTHORIZATION` 줄과 `public`)의
   부분집합인지 본다 — 목록을 여기 베끼지 않는다. 그 DB에 `public.alembic_version`이 있으면 그 값이 Map head인지
   확인한다 — 공용 instance에서는 같은 이름의 admin 소유 DB가 Map의 것이라는 보장이 없다.
3. 그때만 손으로 지운다: `docker exec --user postgres <instance> dropdb --username <admin> --port <p> --force
   <Map DB>`. 그리고 launcher를 일반으로 다시 돌린다.

**R4 거부 — 격리가 `Map database isolation failed`로 멈출 때.** 거부는 transaction 안에서 나므로 ACL·상한은 호출
전 그대로다. stderr의 PostgreSQL `ERROR:` 줄이 이유를 말한다. `Map database isolation preflight failed`면 같은 전제가
멈추기 전에 거부한 것이다 — 런타임은 떠 있고 아무것도 바뀌지 않았다. 아래 첫 두 항목의 이유와 처리가 같다.

- `… is not owned by ktm_feature_schema_owner` / `… is not owned by the Dagster metadata user …` / `… also owns …`:
  env의 DB 이름·metadata user가 이 instance의 Map DB를 가리키지 않는다. `.env`를 고친다 — 울타리를 넓히지 않는다.
- `login … is not a non-superuser LOGIN member of ktm_feature_schema_owner`: `KOR_TRAVEL_MAP_PG_DSN`의 login이 Map
  service login이 아니다. `.env`를 고친다.
- `… is not isolated after the grant (acl=…, public_connect=…, connect_logins={…}, connection_limit=…)`: 목록에
  나온 login이 소유자가 준 grant가 아닌 경로로 CONNECT를 얻는다 — role membership, 또는 다른 grantor가 grant
  option으로 준 grant. 다음으로 찾는다(읽기 전용).

  ```sql
  SELECT r.rolname,
         (SELECT array_agg(g.rolname) FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid
           WHERE m.member = r.oid) AS member_of
    FROM pg_roles r
   WHERE r.rolcanlogin AND NOT r.rolsuper
     AND has_database_privilege(r.oid, '<Map DB>', 'CONNECT');
  SELECT a.grantor::regrole, a.grantee, a.privilege_type, a.is_grantable
    FROM pg_database d, aclexplode(d.datacl) a WHERE d.datname = '<Map DB>';
  ```

  그 경로를 손으로 걷고(`REVOKE <role> FROM <login>`, 또는 그 grantor로 `SET ROLE` 뒤 `REVOKE CONNECT …`)
  launcher를 다시 돌린다.
- **되돌리기**(R4를 풀어야 할 때, 그 instance의 admin으로): `GRANT CONNECT ON DATABASE <app DB> TO PUBLIC;
  GRANT CONNECT ON DATABASE <Dagster DB> TO PUBLIC; ALTER DATABASE <app DB> CONNECTION LIMIT -1;` 다음 수렴·배포가
  다시 건다.

PinVi는 geo 패턴처럼 scoped app role 하나가 자기 database를 소유한다(ADR-46). 종전의 M05 다중 role
topology·catalog reset·role verify one-shot과 그것을 담던 v8 journal receipt는 없어졌다. v8 rebuild
journal·tombstone 모델은 ADR-51 B3에서 코드째 지웠고, 호스트에 남은 v8 파일은 읽지 않는다. v6 manifest는
D-1부터 읽는 곳이 없고(M05는 `deploy-status.json`을 본다) D-2에서 쓰기와 모델 코드를 지웠다 — 호스트에 남은
v6 파일은 더는 갱신되지 않으므로 D-2 이후 되돌릴 수 있는 가장 낮은 Manager는 D-1이다.

rebuildable 환경에서는 cache-target integration이 완전히 inert여야 한다. Map principal registry는 `[]`,
PinVi sync는 `false`, 관련 token·contract scalar는 비어 있고 consumer ID는 Compose 기본값이어야 한다.
설정된 integration은 candidate build나 DB 변경 전에 거부한다.

`deploy`, `rollback`, `cache-target`, `map-ui-auth` 공개 명령은 없다. 최종 schema
backup/restore가 필요해지면 과거 pair/cache state와 독립된 새 primitive로 설계한다.
(`db-backup`은 #177에서 pair/cache와 독립된 primitive로 다시 도입됐다.)

### 7.8 퇴역한 C7 v4 `pinvi-pair capture`

> **실행 금지 · 역사 기록** — application `300`의 current authority는 `deploy-status.json`
> 뿐이다(v6 `pinned-runtime-generation`은 ADR-51 D-2에서 지웠다). `compatible-pair-v4.json`은 legacy
> artifact이며, 이를 생성·갱신·attestation 입력으로 쓰는 절차는 현재 candidate를 증명하지
> 못한다.

현재 Manager CLI에는 `pinvi-pair capture`가 없다. 설치본에 같은 이름의 하위 명령이
보이면 과거 v4 설치본으로 간주한다. 그 명령은 `--help`를 포함해 실행하거나 검사 대상으로
삼지 말고, 정확한 merged trusted Manager release를 먼저 설치한다.

설치 전에는 source revision과 배포 증적만 읽기 전용으로 대조한다. 설치 후에는 top-level
`pinvi-pair` 도움말에서 `rebuild-pinned`와 `rollback-pinvi`만 노출되는지와 `capture`가 parser 단계에서
거부되는지만 확인한다. 이 확인 전에는 rebuild, C7 attestation, consumer acceptance를
재개하지 않는다.

v4 artifact는 current input으로 재사용하지 않는다. 배포가 남기는 `deploy-status.json`만 현재
generation의 provenance로 사용한다.

### 7.9 퇴역한 v4 compatible-pair 설계 (역사 기록 · 실행 금지)

아래는 이전 v4 구현의 근거를 보존한 역사 기록이다. 여기 나오는 command와 state file은 현행
Manager에 존재하지 않으며 실행하면 안 된다. 현재 운영 절차로 해석하지 않는다.

현재 pair의 exact `map_source_revision`에서 Map source `docker-compose.yml`을 읽었을 때
admin/service/profile/public/debug hard-require가 있고 cursor가 아직 없는 source env v3가 manifest
active/rollback 양쪽에만 있고 marker가 없으면, manager는 manifest logical hash를 sibling
`map-production-env-migration-v1.json`의 pending baseline으로 mutation 전에 원자 기록한다. pending은
동일 manifest 재시도만 허용하며 현재 UI admin proxy는 없음 또는 frozen exact다. activation·runtime
격리·전체 smoke가 성공하면 manifest commit 전에 marker를 complete로 바꾸며 manager는 이를 삭제하거나
pending으로 낮추지 않는다. complete 뒤에는 pair rotation으로 slot이 다시 v3/v3가 되어도 admin proxy는
필수 exact다. marker는 fixed-shape 0600 owner regular file이며 corrupt/symlink/wrong owner/mode와 baseline
drift는 fail-close한다. compatible-pair manifest v4와 pair의 exact 9개 필드는 바꾸지 않는다.

source classifier는 profile/public/debug/service를 API-only, admin을 API+frontend, cursor를 v3 전체
scalar tree 0회/v4 API-only exact 1회로 제한한다. API·Dagster·daemon의 `env_file`은 실제 Map
source의 service별 path/options만 허용하고, 허용 파일이 exact commit에 추적돼 있으면 그 내용에도
보호 이름이 없어야 한다. 추적 파일은 exact path의 단일 `100644 blob`, 64 KiB 이하, UTF-8이어야 하며
허용 목록 밖 service는 값이 `null`이어도 `env_file` key 자체를 가질 수 없다.
보호 이름·placeholder가 다른 service나 build/label/command/config/secret
등 다른 source path에 있으면 거부한다. manager candidate와 runtime의 metrics-off·trusted
loopback 검사는 이 source 세대 판정과 섞지 않고 기존 raw/resolved/runtime validator가 담당한다.
`KTDM_C6C_CONTRACT_GENERATION`, Map UI smoke 평문 비밀번호, PinVi admin smoke 계정은 manager `.env`에만 둔다.
이 값들은 compose service env나 다른
`env_file`에 주입하지 않는다. 특히 contract generation은 secret이 아니더라도 배포 판단용 manager-only
값이므로 resolved compose의 command·label·build arg를 포함한 scalar와 runtime Env 어디에도 전달하지
않는다. frozen snapshot과 rollback도 최초 environment snapshot의 Map UI 인증값만 해석하고 hash·session
secret·ops token의 다른 서비스 노출이나 평문 비밀번호 주입을 전역 scalar에서 거부한다. 최초 설치의
manifest가 없는 환경에서는 base dependency부터 전체 토폴로지를 순서대로 bootstrap하고
candidate runtime set 전체 계약을 검증해 최초 v4를 만든다. Map dependent provenance가 없는 v1/v2/v3는
자동 전환하지 않고 거부한다. canonical v4 경로 옆에 저장소 역사상 실제 기본 파일명이었던
`compatible-pair-v2.json` 또는 `compatible-pair-v3.json`이 남아 있어도 빈 state로 간주하지 않는다.
payload를 읽어 자동 변환하지 않으며 symlink·비정규 파일·다른 owner·group/world writable mode를
포함한 어느 legacy artifact든 mutation 전에 operator migration/removal을 요구한다.

이하 v4 설명의 명령과 동작은 **역사 기록이며 실행하지 않는다**. 옛 parser에는
`--verified-compatible`, `--build`, `--wait-timeout` 조합이 있었고 capture가 runtime을 중지·재생성했다.
current CLI에는 capture parser나 v4 attestation 절차가 없으며, current authority는 §7.7이 가리키는
`deploy-status.json`뿐이다.

> **실행 금지** — 역사적 `deploy`의 정확한 명령 문자열은 복사·실행 위험 때문에 의도적으로
> 기록하지 않는다. current authority는 §7.7의 `rebuild-pinned`뿐이며, 이 문단은 현재 운영
> 절차가 아니다.

kor-travel-map API는 uvicorn 기동 전에 `alembic upgrade head`를 실행한다. 대상 마이그레이션이
`CREATE INDEX CONCURRENTLY` 등 `autocommit_block()`을 쓰면 수십 분이 걸릴 수 있는데, `--wait-timeout`
기본값(`docker compose up --wait`의 초 단위 상한, 120)을 넘기면 deploy가 실패로 판정되어
`_recover_previous_pair` rollback이 발동하고 **진행 중이던 마이그레이션 컨테이너가 뜯긴다** —
대상 마이그레이션이 durable한 부분 적용 상태로 남을 수 있다. `--wait-timeout <seconds>`로
1~3600초 사이 값을 지정하면 이 상한을 늘릴 수 있다(범위 밖 값과 int가 아닌 값은 lock 진입 전에
거부한다). 값을 지정하지 않으면 기존과 동일하게 120초를 쓴다.

전용 deploy는 다음 순서를 코드로 강제한다.

1. deployment-wide host lock을 잡고 mode/token/base URL/generation, 단일 canonical base compose의
   host network·PinVi production mode·Map bind port·정확한 loopback base·container identity·다섯 immutable
   image override·`env_file`/secret 격리를 runtime 변경 전에 검사한다. 별도 compose override/include/extends는
   mutation source로 허용하지 않는다. `--build`는 두 저장소 build context가 exact Git root이고
   worktree가 clean인지 검사한 뒤 각 lowercase 40자 `HEAD`를
   `KOR_TRAVEL_MAP_GIT_COMMIT`/`PINVI_SOURCE_REVISION`으로 파생하고 PinVi build mode를
   `production`으로 고정한다. 다섯 candidate image는 runtime `up`과 분리해 먼저 build하고 immutable
   image ID·revision label과 PinVi production label을 검증한다. 사용자가 지정한 값이 파생값과
   다르거나 image label이 유효하지 않으면 첫 container stop/recreate 전에 거부한다. Docker에는
   live checkout 대신 각 `HEAD`의 일회성 Git archive context만 전달해 build 중 변경·원복과 ignored
   파일 혼입을 막는다. raw/resolved build mapping도 이 context, 저장소 내부 지정 Dockerfile,
   provenance arg만 exact 허용하고 external Dockerfile·additional context·secret·target을 거부한다.
   build 유무와 무관하게 manifest active/rollback 합집합을 service별 manager 전용 content-addressed
   retention tag로 additive 보존하고 exact ID를 재검증한다. stale manager tag 정리가 성공해야 다음
   단계로 진행하며, build된 candidate도 첫 container stop 전에 보존한다. 일부 tag 실패는 기존
   reference를 덮어쓰지 않은 채 mutation 전에 중단한다. manifest commit 뒤 새 rollback 밖 tag의
   cleanup 실패는 commit된 runtime을 복구하지 않고 다음 pair mutation 전에 해소한다. explicit
   rollback과 최초 capture도 같은 retention 경계를 사용한다.
2. 현재 active set과 공용 dependency·Map/PinVi UI·Dagster가 canonical resolved Compose의
   service별 readiness 계약을 만족하는지 확인한다. 활성 healthcheck가 있으면 `running + healthy`,
   healthcheck가 없거나 명시적으로 비활성화됐으면 `running`을 요구한다. service 누락·종료,
   선언된 healthcheck의 빈/`starting`/`unhealthy` 상태, malformed/모호한 healthcheck는 모두
   mutation 전에 거부한다. 조회는 `ps --all`을 사용하고 canonical scale/`deploy.replicas`와
   service별 runtime record를 정확히 singleton으로 고정한다. stopped/stale duplicate, 예상 밖
   service, canonical `container_name` drift, payload의 malformed record는 정상 record가 함께
   있어도 거부한다. 현재 Map UI
   container를 inspect해 username·hash·session secret이 frozen environment와 정확히 같은지 검증한 다음,
   login→`/ops/datasets`→logout→재차단 lifecycle을 통과해야 한다. 어느 단계든 실패하면 Docker mutation은
   0이며 기존 runtime도 중지하지 않는다. 통과하면 다섯 runtime을 함께 중지해 mixed set 노출을 막은 뒤
   `--no-deps`로 새 Map API image를 먼저 재생성한다.
   image의 `org.opencontainers.image.revision`을 clean Map `HEAD`와 비교한 뒤에만 직접 read 200,
   무토큰 401,
   cancel token으로 허용된 cancel 계약과 대표 non-cancel schedule command mutation 403을 확인한다.
   실제 running job이 없으면
   존재하지 않는 import-job ID의 404까지 인증 통과 증거로 사용하고, 파괴적 취소는 최종 C7 gate의
   owned job에서 수행한다.
3. `--no-deps`로 Map UI·Dagster web·daemon의 exact candidate image를 재생성하고 공통 Map revision을
   검증한 다음 새 PinVi API image를 재생성한다. PinVi image의
   `org.opencontainers.image.revision`과 `io.pinvi.build.environment=production`을 먼저 검증한 뒤
   PinVi admin ETL/provider-sync에서 canonical 조회가
   200인지 확인한다. owned fixture 취소는 409 `PIPELINE_CANCELLATION_IN_PROGRESS`,
   502 `DAGSTER_TERMINATE_FAILED`, 503 `DAGSTER_UNAVAILABLE` 중 status/code/details/retryability가 정확히
   일치하고 양의 `Retry-After`를 보존해야 한다. 429나 generic code는 실패다.
4. 변경하지 않은 모든 필수 service가 같은 canonical readiness를 계속 만족하는지 확인한 뒤 managed container를 `docker inspect`로
   검사한다. Map API에는 Map 이름 세 개(read/cancel/required), PinVi API에는 대응 token 두 개만,
   Map UI에는 username·PBKDF2 hash·session secret 세 개만 존재해야 한다. runtime `.Config`의
   Env/Cmd/Entrypoint/Labels와 안전하게 순회할 수 있는 모든 scalar에서 confidential 이름·값을 찾고 각
   서비스의 정확한 허용 Env path 외 노출과 UI 평문 비밀번호 주입을 거부한다. username은 Map UI exact
   Env 이름·값만 고정하며 일반 scalar의 동일 문자열은 secret leak으로 처리하지 않는다.
5. Map UI 로그인·`/ops/datasets` 보호 화면·로그아웃·재차단과 PinVi Web login shell을 확인한다.
   PinVi shell은 200·`text/html`·비어 있지 않은 body·일반 `/_next/static/` marker와
   `/_next/static/chunks/app/(admin)/admin/login/page-<hex>.js`를 모두 요구하며, route chunk 없는 generic
   fallback은 거부한다. `Suspense fallback={null}` client page의 hydrated `admin-login-form`과 실제
   로그인 동작은 최종 n150 Playwright가 검증한다. 새
   generation의 Map/PinVi canonical smoke와 runtime 격리를 한 번 더 확인한 뒤에만 active manifest를
   갱신한다.

모든 중간 실패는 배포 시작 시점 active set의 다섯 immutable image를 함께 복원하고 같은 merged
contract·Map/PinVi canonical smoke·UI auth·runtime 검사를 다시 수행한다. 복구 검증도 실패하면 다섯
runtime을 중지하고 명시적인 operator-required 상태로 끝낸다. legacy/과거 generation으로의 부분 fallback은 없다.

> **실행 금지** — 역사적 `rollback`의 정확한 명령 문자열은 복사·실행 위험 때문에 의도적으로
> 기록하지 않는다. current authority는 §7.7의 `rebuild-pinned`뿐이며, 이 문단은 현재 운영
> 절차가 아니다.

rollback 명령은 manifest의 다섯 image ID가 모두 로컬에 있는지 먼저 확인하고 단일 canonical
compose가 전체 계약을 만족하는지 **stop 전에** 확인한다. 다섯 service를 함께 중지한 뒤 Map API
복원·signed smoke, Map dependent 복원·revision 검증, PinVi 복원과 전체 smoke·UI auth·runtime 격리가
모두 일치해야 manifest의 active set을 갱신한다. 실패하면 시작 시점 set을 복구하거나 모두 중지한다.

manifest는 checkout이 아니라
`~/.local/state/kor-travel-docker-manager/<COMPOSE_PROJECT_NAME>/`에 저장한다. production에서는
root와 `compatible-pair-v4.json`/`map-production-env-migration-v1.json` 파일명을
고정하고 모든 path override를 거부한다. lock은 이 state 디렉터리에 없다 — 아래 host 변경 lock
하나다(ADR-51 C-3). manifest version은 bool/string/float 변환 없이
정확한 integer만 허용하고 두 pair의 `recorded_at`은 offset ISO 8601 datetime이어야 한다. 기록은 파일
fsync, 원자 replace, 부모 디렉터리 fsync 순서이며 마지막 fsync 실패 시 이전 byte/mode를 다시 원자
복원·fsync한다. 복원을 완료할 수 없지만 새 byte가 정확히 남아 있으면 rename commit으로 일관되게 취급해
runtime과 manifest가 서로 다른 pair로 갈라지지 않게 한다.

대시보드의 일반 container config 변경·reset·미생성 start fallback도 같은 host lock과 공통 mode 계약을
사용한다. 그 재생성과 복구 재생성은 그 서비스 하나만 `--no-deps`로 한다 — 의존 서비스와 one-shot(db-init,
migrate)은 시작·재생성·재실행하지 않으므로 운영자가 따로 올린다(§7).
compose 파일을 바꾼 뒤 service recreate 또는 RustFS init이 실패하면 원본 byte와 file mode를
원자 복원하고 기존 설정으로 service를 다시 recreate한다. 복원 결과의 config/runtime 성공 여부는 API
500 응답의 `detail.restoration.config_restored`와 `runtime_restored`에 분리해 남기며, 실패한 candidate
설정을 파일에 방치하지 않는다. 첫 Docker mutation이 성공한 뒤 다음 command의 preflight에서 snapshot이나
raw/resolved graph drift를 발견하면 단순 409로 축소하지 않는다. 원래 candidate 오류, `mutation_applied=true`,
복구 시도·성공 여부와 진단을 `COMPOSE_POST_MUTATION_CONTRACT_FAILURE` typed 500으로 반환한다. 이때 config
경로와 `ensure` 모두 mutation 시작 시점의 원본 byte/mode를 먼저 원자 복원하고, 같은 raw/resolved hash와
system snapshot을 재검증한 뒤에만 baseline target runtime을 force-recreate한다. 복원·재검증 실패 시 Docker
recovery는 실행하지 않으며 복구 실패가 원래 계약 오류를 덮지 않는다. preflight drift 뒤 원본 원자 복원마저
실패해 candidate compose가 durable하게 남으면 409/no-mutation으로 축소하지 않고 같은 typed 500에
`config_restored=false`, `mutation_applied=true`를 기록한다.
Compose `wait`는 기본적으로 read-only지만 `--down-project`와
`--down-project=<bool>` 형식은 뒤에 특정 service가 있어도 project 전체 mutation으로 분류해 runtime-set guard와
같은 host lock을 적용한다. runtime `.Config.Env`
목록은 dict로 축약하지 않고 raw 순서로 검사하며 중복 이름을 거부한다. PinVi datetime은 날짜-only나
offset 없는 문자열을 거부하고 timezone offset이 있는 ISO 8601 값만 허용한다.

clean bootstrap result는 `init_results`를 항상 초기화하고 실제 init command가 예외를 내도 실패 결과로
흡수한다. 각 단계 전에 touched service를 기록하므로 이 경로를 포함한 모든 실패에서 transaction이 새로
만든 dependency/API만 제거하고 기존 container는 보존한다. signed Map smoke는 dataset-grid의 canonical
`execution_coverage`, typed `meta`, 각 dataset row의 identity/freshness/schedule/execution/catalog/policy/issue
shape를 검사하고 배열의 `null` 또는 잘못된 원소를 거부한다. PinVi smoke도 repository/asset/job/schedule/
sensor 배열 원소와 nullable datetime을 실제 admin DTO에 맞춰 깊게 검사한다. owned cancel 409/502/503은
fixture root member가 정확히 한 번 존재하고 UUID가 중복되지 않으며 unresolved count가 실제
`pending|cancel_failed` member 수와 같아야 한다. CAS 전이 중에는 0도 허용한다.
created service 제거 또는 기존 stopped service 복원 명령 자체가 예외를 내면 bootstrap 호출 밖으로
전파하지 않고 다섯 runtime halt 결과를 보존한 operator-required 상태로 끝낸다.

production compatible-pair preflight는 Map host bind port와 PinVi Map base URL을 각각 정확히 `12701`과
`http://127.0.0.1:12701`로 고정한다. 둘이 서로 일치하더라도 다른 포트면 첫 container mutation 전에
실패한다. local/development에서는 두 값을 동일하게 맞춘 비표준 포트를 허용한다.

Map capability smoke는 tokenless read의 typed 401뿐 아니라 cancel token의 GET/read, read token의 exact
import-job cancel, cancel token의 schedule mutation을 모두 typed 403 `OPS_SCOPE_FORBIDDEN`으로 확인한다.
올바른 cancel token의 exact path만 typed 404 domain boundary에 도달해야 한다. HTTP status와 RFC7807
`code`가 서로 다르면 실패한다.

PinVi owned cancel은 compatible-pair transaction마다 정확히 한 번만 POST한다. deploy/bootstrap의 첫
검증 결과를 final verification과 recovery에 재사용하며, 이미 요청했지만 결과를 검증하지 못한 경우에는
retryable/uncertain 상태를 바꿀 수 있는 두 번째 요청을 금지하고 fail-close한다. rollback과 그 recovery도
같은 transaction state를 공유한다. full cancel detail은 attempt datetime/error, member lifecycle,
`dagster_runs`, `committed_data_rolled_back=false`, warning을 실제 canonical DTO대로 검사한다. durable attempt가
아직 없는 409 `PIPELINE_CANCELLATION_IN_PROGRESS`만 exact `{root, cancellation: null}` shape를 허용한다.

full 409 attempt의 `unresolved_member_count`는 0을 허용하고 모든 member의 `pending|cancel_failed` 개수와
정확히 같아야 한다. owned root가 이미 resolved이고 child만 unresolved인 경우와 CAS/reconcile 중 잠시 모든
member가 resolved인 경우도 root identity와 member/run topology가 보존되면 canonical이다. retryable attempt의
`cancel_failed` member는 반드시 termination 대상 Dagster run에 결박되고, member와 matching run 모두
retryable structured error를 가진 exact `cancel_failed`여야 한다. 반면 in-progress/definitive CAS drift에서는
`cancel_failed` member와 이미 `cancelled`인 run 조합을 canonical transition으로 허용한다. definitive
attempt는 `409 PIPELINE_CANCELLATION_UNSAFE`+`failed`, timeout은
`503 DAGSTER_TERMINATION_TIMEOUT`+`retryable` pair로만 허용하고, root-only shape는
`409 PIPELINE_CANCELLATION_IN_PROGRESS`에만 한정한다.

in-progress runless `cancel_failed`는 definitive error code만 허용한다. run-backed `cancel_failed`의 run도
실패 snapshot이면 member와 retryable/definitive policy group이 같아야 한다. resolved run-backed member는
`cancelled↔CANCELED`, `done↔SUCCESS`, `failed↔FAILURE`를 정확히 맞춘다. 단,
`provider_feature_load_run`의 failed member와 SUCCESS run 조합은 동일 run에 초기 `done`이 아니었던
`provider_feature_load` child가 함께 있어 tracking failure를 입증할 때만 허용한다.

failed attempt의 top error는 definitive여야 하지만 member/run 증거는 frozen-base mismatch의 definitive
error와 exact run-backed retryable error가 함께 존재할 수 있다. attempt `status`는 `finished_at`/`error`의
DB lifecycle과 정확히 맞고, retry lineage는 self-reference를 금지하며 run-backed unresolved subset만 가진다.
member의 `requires_run_termination`은 frozen `initial_status`·`operation_kind`·Dagster run ID로 다시 계산해
일치해야 하고, run engine timestamp는 terminal result에서만 종료시각과 정렬되어야 한다.

`Retry-After`는 헤더 존재와 양의 정수 파싱 성공을 별도로 검사한다. retryable 502/503은 존재하는 양의
정수만 허용하고 non-retryable 409는 헤더 자체가 없어야 한다. 값은 공백·부호 없는 ASCII `[0-9]+` 중
1..300만 허용하며 Unicode digit, 0, 301 이상도 status와 무관하게 fail-close한다. low-level Compose
mutation parser는 `kill -s/--signal VALUE SERVICE`의 값을 service로
오인하지 않으며, service-less/project-wide·unknown command/option·option value 누락은 다섯 runtime 대상으로
default-deny한다.

Compose option은 command별 의미를 사용한다. `build --pull`, `run --rm`, `rm -s/--stop`은 값을 소비하지
않는 flag이고 `kill -s/--signal`만 다음 signal 값을 소비한다. `docker compose config -o/--output`은
resolved 설정을 파일에 쓰므로 분리·inline·값 누락 여부와 무관하게 mutation capability와 host lock을
요구한다. `config --format json`처럼 명시한 read-only option만 lock 없이 허용하며 unknown/incomplete
option은 runtime-set scope로 default-deny한다.

config/runtime 복원 실패 응답은 `returncode`, `stdout`, `stderr`, `error`를 `detail.restoration` 안에 그대로
보존한다. 미생성 container의 start fallback도 이 nested 복원 진단과 candidate command 결과를 REST 500까지
전달한다.

일반 non-API container config update/reset과 미생성 start-create뿐 아니라 generic ensure/up/create/recreate도
수정하거나 실행할 service만 검사하지 않는다. mutation 전에 raw 문서 전체를 설치된 릴리스 compose
(`.ktdm-release-compose.yml`, installer가 git에서 쓴 읽기 전용 사본)와 대조한다(ADR-51 결정 5). 서비스 env
key·서비스의 다른 필드·top-level 항목마다 후보가 참조하는 **보호 변수**는 원본의 같은 자리가 참조하는 것의
부분집합이어야 한다. 보호 변수는 이름이 민감하거나 값이 `.env` 비밀을 담는 변수다. secret·config mount는 그
항목의 `environment:` 변수를, 값 없는 env key는 같은 이름의 변수를, `env_file`은 언제나 보호된 참조로 센다.
비밀 값이 글자 그대로 들어 있어도 거부한다. 실제 존재하는 non-root `env_file`과 bind source 파일 내용에는
원본이 참조하는 보호 이름과 `.env` 비밀 값이 없어야 한다. resolved 문서는 그 참조를 보간한 결과라 다시
스캔하지 않는다.

mutation source는 단일 canonical compose 파일이다. top-level `include`, service `extends`, process의
`COMPOSE_FILE`, `KOR_TRAVEL_DOCKER_MANAGER_OVERRIDE_FILE`, 실제 존재하는 `docker-compose.override.yml` 중
하나라도 있으면 resolution이나 Docker mutation 전에 fail-close한다. 운영에 필요한 prod 차이는 canonical
base compose의 명시적 environment 보간으로 합쳐야 한다. mutation command 자체도 original compose
directory를 `--project-directory`로 고정하고
`docker compose --env-file /dev/null --project-directory <canonical-directory> -f -`로 완전 해석된
compose JSON을 stdin에서 소비하며 override를 탐색하지 않는다.
transaction 시작 시 `.env`의 존재 여부·byte·device/inode/mode/uid/gid와 process env를 합친 effective
environment를 한 번만 snapshot한다. raw/resolved 검증과 Docker subprocess는 이 frozen mapping만 사용하며,
subprocess 직전에 `.env` 생성·삭제·내용·identity drift를 다시 확인한다. recovery도 최초 snapshot을 재사용하고
새 baseline을 만들지 않는다. snapshot의 값·원문 byte는 repr·오류·로그·hash에 노출하지 않는다. 같은 mutex
안에서 source byte와 include/extends/env/override 부재도 다시 확인하며, raw/resolved 계약을 별도 파일 합성
순서에 맡기지 않는다.

mutation mutex는 `local`이 아닌 모든 모드(production·rehearsal·미지정)에서 compose project나 checkout별
state가 아니라 host 하나의 고정 경로
`/run/lock/kor-travel-docker-manager/global-mutation.lock`(root `0600`, 디렉터리 `0700 root:root`)을 사용한다
(ADR-51 C-2·C-3). 비root 개발용 `local`만 실행 사용자 `$HOME/.local/state/kor-travel-docker-manager/` 아래 lock을
쓴다. 경로는 `.env` 파일 값으로 정하며 프로세스 환경으로 채우지 않고(단 프로세스 모드가 명시적으로 local이 아니면 G — 더 엄격하게만), override는 없다. 경합이면 기다리지 않고
409 `MANAGER_MUTATION_ACTIVE`로 거절한다. lock 안에서 manifest 경로, root `.env`,
canonical compose byte/mode와 external `env_file` 입력을 한 번만 capture한다. `env_file`은 list의 exact
`{path, required, format}` mapping만 허용하며 각 regular file의 존재 여부·byte·device/inode/mode/uid/gid를
동결한다. Docker resolution에는 동결한 byte를 익명 fd로만 제공하고 외부 secret/config file source는 지원하지
않는다. deploy/capture/rollback의 stage, verification, recovery/halt는 모두 같은 transaction snapshot을 사용한다.
첫 mutation 이후 source나 외부 입력 계약이 바뀌면 원래 계약 오류와 recovery 결과를 typed post-mutation 오류로
보존하고, 검증되지 않은 pair를 계속 진행하지 않는다.
복구/halt만 frozen resolved transaction을 사용해 live env/source 재검증을 생략하며, config forward는 exact
candidate transaction, 원본 파일·runtime 복원은 persisted baseline transaction만 사용한다.
pair deploy/rollback과 bootstrap capture는 첫 mutation 전에 manifest active immutable image SHA를 root frozen
입력으로 해석한 별도 recovery transaction을 만들며, forward는 계속 root/candidate transaction을 사용한다.

Map API read/cancel/required 및 PinVi API 대응 read/cancel key는 source 이름뿐 아니라 default/required suffix와
메시지까지 고정된 canonical raw 표현만 허용한다. `env_file`과 외부 파일 경로의 `$VAR`, `${VAR}`, `:-`, `-`,
`:?`, `?`, `:+`, `+`, `$$`를 Compose 의미로 해석하고, 중첩·미완성·지원하지 않는 표현은 fail-close한다.
그 밖의 environment key/value, label, command, build arg, 외부 reference가 ops 또는 manager-only 이름이나 현재
보호값을 참조하면 `COMPOSE_CANDIDATE_PROTECTED_REFERENCE`로 거부한다. raw와 resolved 검증이 모두 끝나기 전에는
compose 파일 또는 container를 변경하는 Docker mutation subprocess를 실행하지 않으며 REST 409 detail에
`stage=candidate_validation`, `mutation_applied=false`를 남긴다.

service `volumes`는 short syntax(`source:target[:mode]`)와 long syntax(`type: bind`)를 모두 source 보간 뒤
compose 파일 디렉터리 기준 canonical path로 해석한다. symlink와 `..`도 최종 실제 경로로 비교하므로 manager
루트 `.env`, compatible-pair manifest/lock, 보호 이름·현재 값이 든 regular file은 read-only mount여도
거부한다. Windows drive/UNC처럼 Linux에서 안전하게 canonicalize할 수 없는 source는 fail-close한다. 반면
Compose 규칙상 named volume인 source는 host file로 읽지 않으며 기존 전체 graph의 보호 이름/reference 검사는
계속 적용한다. top-level secret/config가 `external: true`이거나 내용 없는 external `name`만 제공하면 manager가
내용을 검증할 수 없으므로 service reference를 허용하지 않는다. 현재 canonical API wiring에도 external
secret/config mount 허용 항목은 없다.

기존 DB/RustFS/Geo/Prometheus/Grafana data와 init script처럼 운영자가 관리하는 canonical bind는 현재 persisted
compose의 source/target/access mode가 그대로인 경우에만 유지한다. config API는 top-level `volumes` 정의와 모든
service `volumes` reference를 raw 문서와 Docker-resolved 문서에서 각각 정규화하고, mutex 안에서 persisted
compose의 두 hash와 모두 exact 비교한다. add/remove/source/target/type/mode
변경은 기능상 지원하지 않으며 `COMPOSE_CANDIDATE_PROTECTED_REFERENCE` 409,
`mutation_applied=false`로 끝난다. UI/API 사용자는 `volumes`에 현재 값을 그대로 보내야 하며 env/port/network만
변경할 수 있다. 이 불변 경계 덕분에 운영 데이터 이전 없이 request가 임의 mutable host path를 새로 주입하거나
Docker의 missing-source directory 자동 생성을 유도할 수 없다.

새 named volume은 top-level internal/default 정의와 일치하는 service reference만 허용한다. `local` driver의
non-empty `driver_opts`(`type`, `o=bind|rbind`, `device` 포함), 알 수 없는 driver/option, raw의 명시적 `name` 또는
`external` key, 미선언 service reference는 fail-close한다. resolved volume `name`은 exact
`<canonical-project>_<top-level-alias>`여야 하고 project name을 확정할 수 없으면 named volume 전체를 거부한다.
기존 operator bind도 manager
`.env`·state file의 ancestor 또는 host root를 노출할 수 없고, regular file은 1 MiB 이하 UTF-8 내용 검사를
통과해야 한다.

cAdvisor system bind는 raw literal과 resolved identity 모두 정확히 두 개의 set, 즉 RO `/sys -> /sys`와
RO `/var/run/docker.sock -> /var/run/docker.sock`만 허용한다. Compose는 이 두 bind 외에 cAdvisor 호환성을 위해
`privileged: true`와 `/dev/kmsg` device를 선언한다. named/anonymous/추가 bind, writable mode,
source/target interpolation alias는 모두 거부한다. `/sys`는 root-owned mountpoint/directory이고 source와 parent chain이 group/other-writable이 아니어야
한다. Docker socket은 실제 socket, uid 0, `docker` group, mode `0660`, other-write 금지 계약을 강제한다.
source와 parent chain의 canonical path·inode·device·mode·uid/gid snapshot은 같은 manager mutex 안에서 capture해
compose write 직전과 각 Docker subprocess 직전에 재검증한다. 변경되면 write 전에 중단하거나 이미 쓴 compose
byte를 원자 복원한다. `docker` group 구성원은 Docker daemon을 통해 root-equivalent 권한을 가진다는 기존 Linux
위협 모델에 포함하며, root 또는 동일 권한의 privileged host actor가 mutex 밖에서 filesystem을 교체하는 공격은
이 경계의 보호 대상이 아니다. Docker socket을 `0600`으로 바꾸는 별도 운영 전제는 두지 않는다.

cAdvisor는 더 이상 `/:/rootfs`, `/var/run`, `/var/lib/docker`, `/dev/disk`를 mount하지 않는다.
`--docker_only=true`와 `/sys`, Docker·containerd 소켓의 읽기 전용 마운트 및 `/dev/kmsg` 장치를 사용한다.
Docker의 overlayfs 저장소에는 기존 layerdb가 없으므로 cAdvisor 0.55.1이 containerd에서 컨테이너를 식별한다.
소켓의 마운트 옵션은 API 호출을 제한하지 않는다. C6c는 cAdvisor에만 정확한 경로와 소켓 소유권·권한을 허용한다.
## PostgreSQL 백업

2026-08-17 전용 instance 분리(ADR-37)로 백업 주체가 **넷**이 됐다. 그전까지 절차가 있던
것은 map 하나뿐이었고 geo는 **33GB인데 백업이 0건**이었다(#177). 그 뒤 geo·concierge·
PinVi가 공용 instance(`kor-travel-shared-postgres`, `:11000`)로 옮겼고, 2026-09-28부터
`db-backup`의 `geo`·`geo_dagster`·`concierge`·`pinvi` role은 그 instance를 뜬다(그 전에는
geo 둘과 pinvi가 옛 전용 instance를 겨냥했다 — geo 쪽은 컨테이너가 이미 없어 실패했고,
pinvi 쪽은 아무도 쓰지 않는 동결 사본을 떴다). Map 둘(`map_application`·`map_dagster`)도 ADR-53으로
같은 instance를 뜬다 — 이동 창에서 옛 전용 instance의 마지막 dump는 감사용으로 따로 보관한다.
아래 실측 표는 분리 직후(2026-08-17)의 기록이다.

### 실측 (2026-08-17, n150)

| 인스턴스 | 포트 | 원본 | `pg_dump -Fc --compress=6` | 소요 | `pg_restore -l` |
|---|---|---|---|---|---|
| geo | `12500` | 33 GB | **4.4 GB** | **879초** | 300항목 ✅ |
| concierge | `12600` | 65 MB | 4.6 MB | 2초 | 238항목 ✅ |
| map | `12700` | 6.3 GB | 587 MB | — | 1182항목 ✅ |
| pinvi | `12800` | 11 MB | 236 KB | 1초 | 426항목 ✅ |

**재보기 전에는 "geo를 매일 뜨는 게 현실적인가"에 답할 수 없었다.** 15분/4.4GB면
일 1회가 현실적이고, 7세대를 남겨도 31GB라 현재 여유(118GB) 안이다.

transport(공용 instance `:11000`)는 2026-09-27 손으로 뜬 dump가 **1,011,308,463 B·약 9분**이다
(`kor_travel_transport` 약 13 GB, `kor_travel_transport_dagster` 약 112 MB). 2026-09-28 n150
여유는 04:00 UTC 81.5 GB(19,898,003 블록 x 4 KiB, 그보다 이른 실측은 83.9 GB — 하루 안에도 몇 GB씩
움직인다)이고, 백업 root·Docker 쓰기 층·공용 instance PGDATA가 **한 파일시스템**이다.

### 뜨는 법

host network라 **`-p`가 필수**다. 빠뜨리면 컨테이너 기본값 `5432`를 찾는데 그 포트를
듣는 것이 없어 실패한다(유닉스 소켓도 그 포트에 없다).

수동 `docker exec -e PGPASSWORD=...` 예시는 사용하지 않는다. 비밀번호를 명령행·환경변수로
전달하면 shell history나 process/audit 기록에 남을 수 있다. 현재 정식 경로는 password를
다루지 않는 Unix socket 기반 CLI다.

```bash
ktdctl db-backup create geo --timeout 14400
ktdctl db-backup create concierge --timeout 14400
ktdctl db-backup create map_application --timeout 14400
ktdctl db-backup create pinvi --timeout 14400
ktdctl db-backup create transport --timeout 14400
ktdctl db-backup create dagster_shared --timeout 14400
```

옛 프로젝트별 Dagster metadata DB(`geo_dagster`·`map_dagster`·`transport_dagster` role)는 2026-10-04에 뺐다
(platform-topology.md §7 "4단계 — 옛 메타DB 퇴역") — 4단계의 최종 dump 뒤 `ALLOW_CONNECTIONS false`로 막히고
30일 뒤 DROP된다. 막힌 DB를 뜨면 매일 실패하므로 **호스트 crontab의 `geo_dagster`·`transport_dagster` 줄도
지운다**(이 release 설치 직후, 막기 전에). 그 role로 이미 떠 둔 dump 파일은 Manager가 더 정리하지 않는다 —
손으로 보존·삭제한다. 아래 표와 이 절의 옛 기록에 남은 그 셋은 이력이다.

| role | 컨테이너 | 포트 | user | database |
|---|---|---|---|---|
| geo | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `kor_travel_geo` |
| geo_dagster | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `kor_travel_geo_dagster` |
| concierge | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `kor_travel_concierge` |
| map_application | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `kor_travel_map` |
| map_dagster | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `kor_travel_map_dagster` |
| pinvi | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `pinvi` |
| transport | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `kor_travel_transport` |
| transport_dagster | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `kor_travel_transport_dagster` |
| dagster_shared | `kor-travel-shared-postgres` | 11000 | `shared_admin` | `dagster_shared` |

포트와 user는 코드가 들고 있지 않다 — `db-backup`이 떠 있는 컨테이너의 `-p` 인자와
`POSTGRES_USER`에서 읽는다(위 값은 기본 설정 기준).

**공용 instance의 role은 다섯 프로젝트가 같이 쓰는 cluster를 뜬다.** n150의 부하는 CPU가
아니라 디스크 대기다. `geo`(`kor_travel_geo` 약 35 GB, dump 4.7 GB·약 15분)는 조용한 시간에만
수동으로 뜨고, `rehearse-restore`도 같은 cluster 안에 scratch DB를 만든다는 점을 알고 돌린다.
공용 instance에서 **백업 role이 없는** DB도 있다 — `pinvi_dagster`, `kor_travel_weather`·
`kor_travel_weather_dagster`. 이 저장소가 그 셋의 백업을 만들지 않는다는 뜻이다. transport 둘은
2026-09-28 오너 결정으로 `transport`·`transport_dagster` role이 됐다 — transport 저장소의 자체
cron(`POST /v1/admin/backups`)은 2026-09-05 뒤로 dump를 하나도 남기지 않았고, Dagster metadata
DB는 백업이 아예 없었다.

### 산출물 3종 세트

dump 하나만 두지 않는다. **`.sha256`과 `.manifest`가 없으면 "복원 가능한 백업"이 아니라
"복원해 봐야 아는 파일"이다.**

```
~/backups/<인스턴스>/<날짜>-<태그>.dump
~/backups/<인스턴스>/<날짜>-<태그>.dump.sha256    # 파일명은 반드시 <dump 이름>.sha256
~/backups/<인스턴스>/<날짜>-<태그>.manifest       # 복구 때 대조할 값
```

> ⚠️ sha256 파일명을 `<태그>.sha256`(dump 확장자 없이)으로 두지 마라. 2026-08-17에
> 두 형식이 섞여 있어서, 한쪽을 가정한 검사가 다른 쪽을 **조용히 건너뛰었다** —
> 파일은 멀쩡한데 "sha256 없음"으로 넘어갔다. `sha256sum -c`가 그대로 먹는 형태로 통일한다.

manifest에 넣을 것: `created_at_unix` · `instance`(컨테이너 + `127.0.0.1:포트`) · `database` ·
`duration_sec` · `toc_entry_count` · `db_size_bytes` · `alembic_head`. **포트를 적었으면 포트가 바뀔 때
같이 고쳐야 한다** — 2026-08-17에 map manifest가 죽은 `12703`을 가리키고 있었고, 복구할
사람이 그 값을 보고 죽은 포트로 간다. 고칠 때는 `port_corrected=` 같은 이력 줄을 남긴다.
조용히 고치면 다음 사람이 그 값을 못 믿는다.

권한은 **600**이다. 각 저장소의 비밀 보관 규정(kor-travel-map `docs/external-apis.md` §1.1)이
dump를 포함한다 — dump는 DB 전체를 담는다.

### 복원

**map은** kor-travel-map `docs/backup-restore.md` **§8.1 prod 복구**가 정본이다
(옆에 복원 → 대조 → rename 교체 → **ACL 재조정** → ETL 검증). `pg_dump -d <db>`가
role·ACL을 담지 않으므로 `--no-owner --no-privileges` 복원 뒤 ACL 재조정이 필수다 —
빼먹으면 기동은 되고 쿼리에서 permission denied가 난다.

**geo·concierge·pinvi는** 각 프로젝트 alembic이 스키마를 소유하므로 복원 후 그쪽
migration을 태운다. 빈 PGDATA에서 시작할 때 superuser 확장이 먼저 있어야 하는 함정은
이슈 #109에 있다.

### `ktdctl db-backup` (issue #177 결선 — 위 수동 절차의 CLI화)

> **geo는 앱 레벨 백업이 정본이다(2026-08-18).** kor-travel-geo에는 T-228~244·T-290g의 완결된 백업 체계
> (`db_backup` Dagster job → pg_dump 디렉터리 + zstd `.tar.zst`, manifest·sha256·verify·restore drill·hot-swap·
> retention janitor, admin UI 카탈로그)가 있고, prod에서는 `.env`의 `KOR_TRAVEL_GEO_BACKUP_SCHEDULE_ENABLED=true`
> (+`_INTERVAL_HOURS=336`, `_ARTIFACT_TTL_DAYS=7`, `_RETENTION_KEEP_MIN=3`)를 준다 — 주기는 2026-09-29
> 오너 결정으로 24h에서 2주(336h)로 바꿨고, keep_min 하한 덕에 최신 3본(약 6주)이 남는다. 첫 자동 백업은
> 2026-08-18T00:15Z에 4.71 GB로 성공했다(`KOR_TRAVEL_GEO_BACKUP_DIR`). 단, 주기 실행과 bounded
> retention은 Dagster `scheduled_backup`(*/15 run-due)과 `backup_retention_janitor_daily`(06:00)가
> 모두 RUNNING이고 최근 run이 성공해야 성립한다. `ktdctl db-backup`을 geo에도 주기 실행하면
> **중복(2×4.7 GB/일)**이므로 application DB role인 `geo`에서는 수동 비상 백업으로만 사용한다.
> `geo_dagster`는 별도 metadata DB라 standalone 주기 백업 대상으로 남긴다.

위 "뜨는 법" 수작업을 대체하는 CLI다. 여덟 role(`geo`/`geo_dagster`/`concierge`/
`map_application`/`map_dagster`/`pinvi`/`transport`/`transport_dagster`)을 지원하고, 포트·admin role 이름을
하드코딩하지 않고 살아있는 컨테이너(`docker inspect`)에서 읽는다 — `.env`가
기본 포트를 덮어썼거나 role 이름이 프로젝트마다 달라도 항상 실제 기동값과
일치한다. 연결은 TCP가 아니라 `docker exec --user postgres` + unix socket이라
어떤 postgres 비밀번호도 읽거나 다루지 않는다.

```bash
ktdctl db-backup create concierge
ktdctl db-backup list concierge
ktdctl db-backup gc concierge --keep 7
ktdctl db-backup restore-plan concierge [--file <name>] [--json]      # 읽기 전용
ktdctl db-backup rehearse-restore concierge [--file <name>] [--timeout <초>] [--json]
```

리허설은 컨테이너 안 pg_restore에도 유한 timeout을 적용하고, 이번 호출의 생성 성공이
확인된 scratch만 강제 정리한 뒤 DB/backend 부재를 재조회한다. 정리 실패는 blocking이며
원 복원 오류를 보존한다. 세션의 병렬 인덱스 worker만 끈다. 상세한 한계와 격리 검증은
[복원 리허설 timeout](restore-rehearsal-timeout.md)을 따른다.

#### 디스크 여유 — `create`·`rehearse-restore`는 시작 전에 role마다 확인한다

`create`는 pg_dump를 **시작하기 전에** 백업 root 파일시스템의 여유를 재고, 모자라면 아무것도
시작하지 않고 거부한다(CLI exit 2, `StandaloneBackupInsufficientSpaceError`). 필요량은 전역 상수가
아니라 **그 role의 database**에서 나온다:

```
필요량 = 2 x 예상 dump + 예약분
예약분 = max(2 GiB, 그 instance의 살아있는 max_wal_size + 1 GiB)
예상 dump = 이 자리(컨테이너·database)에서 뜬 가장 최근 dump x max(1, 지금 DB 크기 / 그때 DB 크기)
          = (그런 dump가 없으면) min(1.25 x 테이블 크기 합, 지금 DB 크기)
            테이블 크기 합 = 그 database의 sum(pg_table_size) (relkind r·m, 인덱스 제외)
          = (운영자가 --expected-dump-bytes N을 주면) N
```

- **2배인 이유**: pg_dump는 컨테이너 `/tmp`(Docker 쓰기 층)에 먼저 쓰고 host로 복사한 뒤에야
  지운다. 복사가 끝날 때까지 두 벌이 있다. n150은 백업 root·Docker 쓰기 층·공용 instance
  PGDATA가 한 파일시스템이라 이 계산이 정확하다. Docker 쓰기 층이 **다른** 파일시스템인
  호스트에서는 백업 root 쪽은 보수적이 되고, Docker 쪽은 이 확인이 보지 않는다.
- **첫 실행 상한에서 인덱스를 빼는 이유**: custom format dump에는 인덱스 페이지가 없다(정의
  한 줄뿐이고 복원 때 다시 만든다). DB 크기로만 잡으면 인덱스가 큰 database(geo)는 필요량이
  부풀어 멀쩡한 백업을 거부한다. 1.25는 행이 COPY 텍스트가 되며 커질 수 있는 몫이다
  (bytea·geometry는 hex로 두 배, `--compress=6`이 대부분 되돌린다). 인덱스가 거의 없는
  database에서는 DB 크기 쪽이 작으므로 둘 중 작은 것을 쓴다. 테이블 크기는 첫 실행에만
  그 database에 붙어서(`--dbname <db>`) 묻는다.
- **예약분**: 백업이 끝난 뒤에도 남겨 둘 몫이다 — 디스크가 차면 다섯 프로젝트의 DB가 WAL을
  못 써서 멈춘다. 그래서 dump를 뜨는 **그 instance**의 `max_wal_size`를 읽어 그보다 1 GiB 크게
  잡고, 2 GiB 밑으로는 내리지 않는다. 값은 추정 방식(`--expected-dump-bytes` 여부)과 상관없이
  시작 전에 한 번(`docker exec … psql --dbname postgres`) 읽고, 못 읽으면 pg_dump 전에 거부한다. 고정
  2 GiB였을 때의 근거("공용 instance `max_wal_size` 1GB보다 넉넉하다")는 D4 튜닝(ADR-53)이
  2GB로 올리면서 깨진다 — 튜닝 뒤 공용 instance의 예약분은 3 GiB다(값은 매번 살아있는
  instance에서 읽는다). 덮는 것은 **그 instance의** WAL뿐이다 — ADR-53(M2)으로 Map 전용 instance가
  퇴역한 뒤 Manager가 관리하는 instance는 공용 하나다.
- **`--expected-dump-bytes N`**: 추정만 운영자 값으로 바꾼다. 확인은 끄지 않는다(필요량
  2N + 예약분). 쓴 값은 stderr(cron 로그)와 거부 문구에 남는다. 이 자리에서 뜬
  dump가 없어 상한이 보수적일 때의 비상 백업용이다.
- **timeout은 role별로 나누지 않는다.** 멈춘 명령의 상한(기본 4시간)이지 자원 가드가 아니다.
  가장 큰 geo도 실측 880초, transport는 약 9분이다.
- 읽지 못하는 manifest(JSON이 아니거나 UTF-8이 아닌 것)는 추정에서 건너뛴다(상한 쪽으로 떨어질
  뿐, 새 백업을 막지 않는다). 다른 자리에서 뜬 dump는 다른 데이터라 추정에 쓰지 않는다.
- 동시에 도는 **다른** role의 백업은 계산에 넣지 않는다(각자 시작 시점의 여유만 본다).
  큰 role끼리는 cron 시각을 겹치지 않게 둔다.
- **`rehearse-restore`도 copy-in·`createdb` 전에 잰다.** 필요량 = manifest의 database 크기
  (scratch DB가 그만큼 자란다) + dump 크기(컨테이너 `/tmp` 사본) + 그 instance의 `max_wal_size`
  (pg_restore·인덱스 생성이 쌓는 WAL) + 예약분(create와 같은 식). scratch DB는 원본과 **같은
  PGDATA**에 생기므로 create보다 위험하다. 값은 전부 manifest와 살아있는 instance에서 나온다 —
  예: `transport`(2026-09-29 n150 실측 `pg_database_size` 15.4 GB, 마지막 dump 1.01 GB)는 D4 뒤
  15.4 GB + 1.01 GB + 2 GiB + 3 GiB ≈ 21.8 GB다. **WAL을 두 번 센다 — 일부러 보수적이다.** pg_wal은
  누가 쓰든 한 `max_wal_size`(soft)로 묶이므로 엄밀히는 한 번이면 되지만(같은 예에서 약 19.6 GB),
  모자라서 멈추는 쪽이 리허설이 아니라 같은 PGDATA의 모든 테넌트라 여유를 더 둔다. 거부는 시작 전이다.

| role | 첫 실행(이 자리에서 뜬 dump 없음) | 한 번 뜬 뒤 |
|---|---|---|
| `geo` | 2 x min(1.25 x 테이블 합, 약 35 GiB) + 3 GiB — 최대 73 GiB(78.4 GB), 인덱스만큼 작다 | 2 x 4.7 GB + 3 GiB ≈ 12.6 GB |
| `transport` | 최대 2 x DB 크기 + 3 GiB(2026-09-29 15.4 GB로 ≈ 34.0 GB) | 2 x 1.01 GB + 3 GiB ≈ 5.2 GB |
| `transport_dagster` | 최대 2 x 약 112 MB + 3 GiB ≈ 3.4 GB | 더 작다 |
| `pinvi`·`concierge`·`geo_dagster` | — | 예약분 + 수 MB |

**geo는 지금 첫 실행 상태다.** #429가 옛 instance의 dump를 `legacy/`로 옮겨 `~/backups/geo`가
비어 있다. 이전 판은 geo 첫 실행 필요량을 "≈ 72 GB"로 적었는데 그 72는 **GiB**다 — 77.3 GB.
2026-09-28 04:00 UTC n150 여유는 19,898,003 블록 x 4 KiB = 81.5 GB였으므로 옛 상한(DB 크기)으로는
**약 4.2 GB 차이**였고, transport 보존분(약 3 GB)이 쌓이면 1 GB 남짓이 된다. geo DB가 1 GB 자랄
때마다 옛 상한은 2 GB 는다 — 곧 geo 비상 백업이 거부될 자리였다. 그래서 첫 실행 상한에서 인덱스를
뺐다. geo의 테이블 합은 n150에서 재지 않았다(운영 DB에 질의하지 않았다). 운영자가 재려면:

```bash
docker exec --user postgres kor-travel-shared-postgres psql --username shared_admin --port 11000 \
  --dbname kor_travel_geo --no-psqlrc -tAc \
  "SELECT pg_size_pretty(sum(pg_table_size(oid))) FROM pg_class WHERE relkind IN ('r','m')"
```

그래도 모자라면 `--expected-dump-bytes`로 뜬다 — 옛 geo dump가 약 4.7 GB였으므로
`ktdctl db-backup create geo --expected-dump-bytes 6000000000`이면 필요량은 2N + 예약분, D4 뒤
공용 instance(예약분 3 GiB)에서 약 15.2 GB다. 한 번 뜨고 나면 그다음부터는 그 dump 크기에서
출발한다(4.7 GB면 2 x 4.7 GB + 3 GiB ≈ 12.6 GB). 예약분은 거부 문구에 그대로 찍힌다.

#### `restore-plan` — 복원하기 전에 "복원할 수 있는가"를 먼저 묻는다

**실제 role DB로 덮어쓰는 파괴적 복원 명령은 아직 없다** — 그 결정은 오너가 이미
로드맵 뒤로 미뤄 두었다(`docs/general-mgmt-audit.md` GM-07 검증 노트, 2026-08-28
journal). `restore-plan`을 먼저 만든 이유는, 목록에 백업이 보이는 것과 그 백업으로
실제 복원할 수 있는 것이 다르기 때문이다 — dump가 잘려 있어도, digest가 manifest와
어긋나도, live schema revision이 백업 시점과 달라도 목록은 똑같이 보인다.

계획은 아무것도 바꾸지 않고 다음을 답한다:

- 어느 dump를 쓸 것인가(생략 시 가장 최근).
- **digest를 다시 계산해** manifest와 대조한다. manifest에 적힌 값을 그대로 믿으면 이
  점검은 아무것도 검증하지 않는다.
- 크기가 manifest와 같은가(잘린 dump 탐지).
- live schema revision과 백업 시점 revision이 같은가.
- 어느 컨테이너가 영향을 받는가.

- dump를 뜬 자리(manifest의 `instance`에서 컨테이너와 database)가 이 role이 지금 뜨는
  자리와 같은가. 다르면 무결성이 멀쩡해도 **다른 데이터**다(`INSTANCE_MISMATCH`).

차단(`DUMP_MISSING`·`SIZE_MISMATCH`·`SHA256_MISMATCH`·`INSTANCE_MISMATCH`·`INSTANCE_UNREACHABLE`)과 참고
(`HEAD_MISMATCH`·`LIVE_HEAD_UNKNOWN`·`MANIFEST_HEAD_UNKNOWN`)를 구분한다. schema revision
불일치는 **차단이 아니다** — 복원 자체는 가능하고, 코드가 기대하는 schema보다 과거로
간다는 사실을 알고 결정하는 것이 사람의 몫이다. 차단 요인이 있으면 exit 1이라 스크립트
게이트로 쓸 수 있다.

#### `rehearse-restore` — 이 백업이 실제로 복원되는지 scratch DB에서 증명한다

`restore-plan`이 통과(차단 없음)한 백업만 시도한다. **대상과 같은, 실행 중인 postgres
인스턴스** 안에 이름이 겹치지 않는 scratch 데이터베이스
(`ktdm_rehearsal_<epoch>_<random>`)를 만들어 그 안에만 `pg_restore`하고, 검증이
끝나면 **성공이든 실패든 항상** scratch DB와 컨테이너 안의 dump 사본을 지운다 — 운영
DB(`concierge`/`geo` 등 실제 role 데이터베이스)는 어떤 경로로도 건드리지 않는다.
이름에 role을 넣지 않고 epoch+무작위 접미사만 쓰는 이유는 `geo`/`geo_dagster`,
`map_application`/`map_dagster`처럼 컨테이너를 공유하는 role 쌍이 같은 초에 각자
리허설을 시작해도 이름이 절대 겹치지 않게 하기 위함이다 — role별 `_role_lock`은
같은 role의 중복 실행만 막고 컨테이너 공유까지는 막지 않는다.

**운영 비용 — 실제 서비스 중인 인스턴스에 부하를 준다.** scratch DB로의 `pg_restore`는
같은 postgres 프로세스 안에서 실행되므로 CPU·IO·커넥션을 실제 서비스와 공유한다.
`map_application`처럼 큰 role은 복원 자체가 90분 이상 걸릴 수 있고(대시보드 "백업
이력" 실측 참고), 그동안 scratch DB가 원본과 비슷한 만큼의 디스크를 추가로 쓴다.
**트래픽이 적은 시간대에 실행**하고, 여러 role을 한 번에 리허설하지 말 것. 03:15/
03:30/03:55 cron(`geo_dagster`/`concierge`/`pinvi` 백업 생성)과 겹치면 `_role_lock`이
그 role의 backup 생성을 "another rehearsal is already running for this role"로
거부하고 wrapper는 `set -eu`로 그대로 중단한다 — 자동화 없이 수동으로만 돌리는 지금
단계에서는 저 cron 시각을 피해서 실행할 것.

검증 항목:

- `pg_restore` exit code(경고성 stderr는 실패로 치지 않는다 — 성공한 복원도 notice를
  낼 수 있다).
- 복원된 scratch DB의 schema revision이 manifest의 `alembic_head`와 같은가
  (`REHEARSAL_HEAD_MISMATCH`, 차단).
- 복원된 scratch DB 크기가 0바이트가 아닌가(`REHEARSAL_EMPTY_DATABASE`, 차단) —
  드물게만 걸린다(갓 만든 빈 DB도 카탈로그만으로 몇 MB다). 실제로 부분 복원을 잡는
  것은 다음 항목이다.
- 복원된 크기가 백업 시점 크기(manifest의 `db_size_bytes`)의 50% 미만인가
  (`REHEARSAL_SIZE_SHORTFALL`, 차단) — TOC가 일부만 적용된 부분 복원 탐지.

모두 통과해야 `verified: true`이고 exit 0이다.

**잔해 처리.** 프로세스가 `kill -9`나 OOM으로 죽으면 `finally` cleanup이 못 돌아
scratch DB와 컨테이너 안 dump 사본이 남을 수 있다 — `db-backup list`/`gc`는 파일
manifest만 보므로 이 DB 잔해를 발견하지 못한다. 다음 `rehearse-restore` 실행(같은
role이 아니어도 된다, 인스턴스가 같으면 된다)이 시작할 때마다 이름이
`ktdm_rehearsal_`로 시작하고 6시간보다 오래된 DB를 스스로 찾아 지운다
(`STALE_REHEARSAL_DATABASES_CLEANED` 참고 finding으로 결과에 남는다). 급하게 수동
확인이 필요하면 `docker exec <container> psql -U <admin> -c "SELECT datname FROM
pg_database WHERE datname LIKE 'ktdm_rehearsal_%'"`로 잔해를 조회하고 `dropdb`로
직접 지울 수 있다. dropdb 자체가 실패(예: 아직 연결이 남아 있음)해도 예외로 삼키지
않고 `REHEARSAL_CLEANUP_INCOMPLETE` finding으로 남긴다.

실제 role DB로 덮어쓰는 경로(운영자가 직접 압박받는 장애 대응 시나리오)는 writer
정지/재기동 절차 설계가 별도로 필요해 의도적으로 범위 밖에 남아 있다 — 장애 시에는
여전히 각 프로젝트의 수동 `pg_restore` 절차를 따른다. 주기 자동화(cron/systemd
timer)도 아직 없다 — 지금은 운영자가 수동으로 트리거하는 1차 primitive다.

geo application DB는 위 앱 레벨 백업이 정본이다. 운영자가 장애 대응을 위해 한 번만 수동 dump가 필요할 때는
`ktdctl db-backup create geo --timeout <초>`처럼 명시적으로 실행하고, cron/systemd timer에는 넣지 않는다.
`geo_dagster`는 앱 백업이 대신하지 않으므로 아래 wrapper 예시에 남긴다.

산출물은 위 "산출물 3종 세트" 관례를 그대로 따른다(`<role>-<ts>.dump` ·
`<role>-<ts>.dump.sha256`(`sha256sum -c` 그대로 먹는 형태) · `<role>-<ts>.manifest`
— `created_at_unix`·`duration_sec`·`instance`·`db_size_bytes`·`toc_entry_count`(pg_restore
-l TOC 항목 수 — 위 수동 검증과 같은 sanity check)·`alembic_head`(best-effort,
`public`/`app` schema 순서로 시도) 포함). 주기 실행은
`scripts/run-standalone-backup.sh <role> <keep>`을 cron/systemd timer에 건다.
`geo` role은 앱 레벨 백업과 중복되므로 이 wrapper의 주기 실행 예시에서 제외한다. 같은 role의 동시 실행은 `~/backups/<role>/
.backup.lock`(`flock`)으로 막는다.

`gc --keep N`은 이 role이 **지금 뜨는 자리**(컨테이너와 database)의 dump끼리만 세서 최신 N개를
남긴다. 다른 자리에서 뜬 dump(role이 instance를 옮기기 전의 것)는 지우지 않고 매번
`kept N dump(s) taken from another instance`로 알린다. 한 줄로 세면 새 dump가 N개 쌓이는 순간
옛 데이터의 유일한 사본이 조용히 사라진다(2026-09-28 PinVi 옛 전용 instance의 dump 7개가
그랬을 것이다). 옮길지 지울지는 사람이 정한다 — 보관은 `~/backups/legacy/` 아래가 관례다.

cron은 crontab 줄이 가리키는 체크아웃의 wrapper와 `ktdctl`을 부른다. 설치본(`/opt`)을
갱신해도 그 체크아웃은 그대로다. n150에서는 `/home/digitie/kor-travel-docker-manager`(git이
아닌 사본)이고, 설치 뒤 `backend/src`·`config/docker-targets.yml`·
`scripts/run-standalone-backup.sh`를 설치본과 **함께** 맞춰야 한다(2026-09-20에 `backend/src`만
맞춰 `compose_binds 절이 없다`로 매일 실패했다). 그 사본의 `config/`에는 떠 있는
Prometheus/Grafana가 마운트하는 파일도 있으므로 `config/` 전체를 덮거나 `--delete`로 맞추지 않는다.

**`dagster_shared`는 그 사본을 쓰지 않는다.** 그 줄은 처음부터 설치본 경로
`/opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh`로 건다 — 옛 사본의 허용 목록에는
이 role이 없어 exit 2로 끝나고, 설치본은 trusted install이 git에서 매번 다시 쓰므로 맞출 것이 없다.
설치본의 `ktdctl`은 비-root cron 계정(`digitie`)으로 돈다(2026-09-30 n150 실측: 같은 경로의
`db-backup list concierge`). 2단계 검증은 crontab 줄의 명령을 cron 계정으로 **같은 경로·같은 env로**
한 번 돌리는 것이다(줄은 wrapper 머리). 나머지 다섯 줄을 설치본으로 옮기는 것은 별도 과제다
(tasks.md "crontab이 개발 체크아웃을 실행한다").

Manager backend가 root service로 실행되고 operator가 별도 계정으로 CLI를 실행하는
환경에서는 두 프로세스가 `Path.home()`을 서로 다르게 해석한다. 따라서 백업 root는
`KTDM_BACKUP_ROOT=<operator-owned-absolute-backup-root>`처럼 명시하고 API와 CLI가
같은 절대 경로를 사용하게 한다. 이 값을 생략하면 backend가 `/root/backups`에 새
목록을 만들 수 있어 UI가 CLI 백업을 보지 못한다.

#### 공유 그룹(setgid) — UI와 cron이 같은 디렉터리를 쓸 때

`POST /api/v1/backups/{role}`이 생기면서 백업을 만드는 주체가 둘이 된다. 두 주체가 서로의
산출물을 읽고 지우려면 **디렉터리** 쓰기 권한이 필요하다(unlink는 파일 권한이 아니라
디렉터리 권한이다). 그래서 `KTDM_BACKUP_SHARED_GROUP`(그룹 이름 또는 gid)을 선언하면
산출물이 `0640`, 디렉터리는 setgid `2770` 계약으로 다뤄진다. 선언하지 않으면 기존
`0700`/`0600` 그대로다 — 아무도 요구하지 않은 권한 완화를 기본값으로 만들지 않는다.

전제(코드가 만들지 않고 **확인만** 한다. 운영자가 건 setgid/ACL을 코드가 추측해 되돌리면
조용히 원상복구되기 때문이다):

```bash
sudo groupadd ktdm-backup
sudo usermod -aG ktdm-backup <backend-user>
sudo usermod -aG ktdm-backup <cron-user>
sudo chgrp -R ktdm-backup "$KTDM_BACKUP_ROOT"
# 디렉터리만 setgid 2770으로 만든다. `chmod -R 2770`은 **dump 파일까지** group-writable·
# 실행 가능으로 만들어 코드가 강제하는 0640 정책과 어긋난다.
sudo find "$KTDM_BACKUP_ROOT" -type d -exec chmod 2770 {} +
sudo find "$KTDM_BACKUP_ROOT" -type f -exec chmod 0640 {} +
# 보조 그룹은 프로세스 재기동 후에야 반영된다.
```

전제가 깨져 있으면 백업이 **시작되지 않고** 위 복구 명령과 함께 거부한다. setgid가 실제로
먹지 않아 산출물이 다른 그룹에 떨어지면 그 dump를 **지우고** 실패한다 — 목록에는 보이는데
아무도 못 읽는 백업은 "백업이 있다"는 거짓 안전감만 만든다.

값은 **양쪽에** 있어야 한다. backend는 `.env`를 읽지만 `ktdctl`은 읽지 않으므로 cron에는 crontab의
환경 줄(`KTDM_BACKUP_SHARED_GROUP=ktdm-backup`, 백업 줄 위)로 준다. cron에만 없으면 cron의 다음
실행이 role 디렉터리를 `0700`으로 되돌려 setgid를 벗기고 UI 생성이 거부된다.

선언하지 않은 설치본에서는 `POST /api/v1/backups/{role}`이 backend의 euid와 role 디렉터리(없으면
그 부모)의 소유자를 비교해, 다르면 job을 시작하지 않고 409로 거부한다. 그 자리에 UI가 쓰면 다른
계정의 cron이 그 산출물을 읽지도 치우지도 못해서다 — 경로 둘은 아래 "transport 주기 백업 — 실패를
누가 보는가"에 있다.

#### job 폴링의 단일 프로세스 전제

`POST`가 돌려주는 job id는 **프로세스 메모리**에 있다. uvicorn을 `--workers 2` 이상으로
띄우면 폴링이 다른 worker에 닿아 404가 난다. 운영 기동은 worker 1개이므로 성립하지만,
worker를 늘리려면 `services/job_runner.py`부터 durable store로 바꿔야 한다. job 기록의
소실은 데이터 손실이 아니다 — 무엇이 남았는지의 권위는 언제나 디스크의 manifest다.

**재기동 위험**: role lock은 이 프로세스가 쥔 `flock`이다. 종료하면 락은 풀리지만 컨테이너
안의 `pg_dump`는 계속 돈다. UI가 시작한 백업이 도는 동안 backend를 재기동하면 같은 DB에
두 번째 `pg_dump`가 붙을 수 있다.

#### gc의 동작 변화

`gc`는 이제 role lock을 잡고, **manifest 없는 고아 dump를 함께 수거**한다(중단된 create가
copy-out과 manifest 쓰기 사이에서 죽으면 그 dump는 어떤 목록에도 뜨지 않고 어떤 gc도
지우지 않아 영구히 디스크를 먹는다). manifest 내용의 `backup_filename`이 자기 파일 이름과
다르거나 role이 디렉터리와 어긋나면 **그 role의 gc 전체를 거부한다** — 그대로 두면 남겨야
할 최신 dump를 지우고 손상된 manifest는 남아 매 실행마다 같은 오삭제를 반복한다.

기존 plain-text manifest를 새 standalone JSON manifest와 같은 role directory에 두지
않는다. 새 parser가 schema 오류로 fail-close하므로 dump·sha256·manifest triplet을
`${KTDM_BACKUP_ROOT}/legacy/<role>/`에 보존 이동하고, active directory에는 새 형식
3종 세트만 둔다. 삭제 대신 격리하므로 수동 복구 자료는 남는다.

legacy triplet 격리는 role lock을 잡은 뒤 다음 순서로 한다.

1. `KTDM_BACKUP_ROOT`가 절대 경로인지 확인하고 `<root>/<role>`의 dump·`.sha256`·
   `.manifest` 세 파일이 모두 있는지 확인한다. 이동 전 `sha256sum -c`가 실패하면
   이동하지 않는다.
2. `<root>/legacy/<role>`을 0700으로 만들고 세 파일을 같은 filesystem 안에서
   각각 이동한다. 중단되면 파일이 있는 쪽을 기준으로 부족한 파일만 재개하며 삭제하지
   않는다. 대상은 새 active directory가 아니라 항상 같은 `KTDM_BACKUP_ROOT` 아래다.
3. 이동 후 legacy 파일 수·소유자·0600 권한·sha256을 다시 확인하고 active directory에
   plain-text manifest가 남지 않았는지 확인한다. 되돌릴 때도 role lock 안에서 같은
   세 파일을 active directory로 함께 이동한 뒤 `list`와 sha256 검증을 다시 실행한다.

2026-08-20 n150 실증에서는 `CRON_TZ=UTC`를 포함해
`geo_dagster`·`concierge`·`pinvi`에 wrapper cron을 설치했다(03:15/03:30/03:55,
keep 4/7/7). geo application은 앱 레벨
백업이 정본이고 Map application/Dagster 주기화는 kor-travel-map #148 정책이므로
이 wrapper에 넣지 않았다.

Map application DB는 서버의 별도 스크립트가 한 달에 한 번 뜬다. 덤프가 커서 우선순위를 낮추고 천천히 쓰며, 배포나 다른 백업과
겹치면 다음 날로 미룬다. 며칠 안에 못 하면 Telegram으로 알리고 다음 달로 넘긴다. 이 스크립트가 만든 것만 최신 7개를 남긴다.
기간으로는 지우지 않으므로 다음 백업이 늦어도 마지막 백업은 남는다. 관리 화면의 신선도 표에는 Map이 없다.
미뤘거나 실패했다는 알림이 오면 cron이 부르는 `map_monthly_backup.py`와 백업 root의 `map_application.log` 마지막 실행을 본다. 로그에 이유가 한 줄로 있다.
같은 환경 변수로 그 스크립트에 `--check`를 주면 아무것도 바꾸지 않고 지금 할 수 있는지, 다음 할 날이 언제인지 알려 준다.

2026-09-28부터 wrapper가 `transport`·`transport_dagster`도 받는다. 권장 주기(UTC):
`transport_dagster`는 매일 16:50(01:50 KST, keep 7), `transport`는 3일마다 17:30(`*/3`, 02:30 KST,
keep 3 — dump 약 1 GB라 세 벌 약 3 GB). **transport 자신의 Dagster job을 피한 자리다**
(`kor-travel-transport` `backend/app/dagster/definitions.py`, Asia/Seoul): 매시 :00(KRIC 시간표),
00:00·06:40·16:00(유가), 03:00(rail·maritime reference), 03:30(bus reference), 02:15부터 4시간마다(ferry),
5분마다(airport·highway — 가볍다). 첫 판이 권했던 18:30 UTC는 03:30 KST라 bus reference와 정확히
겹쳤다. transport 저장소의 자체 cron 줄(18:00 UTC)은 두 role이 검증된 dump를 하나씩 남긴 **뒤에**
걷어낸다. 그 사이 둘이 같은 DB에서 겹치면 Manager 쪽이 `pg_stat_activity`에서 pg_dump를 보고
시작하지 않는다(`already running`, exit 2).

읽기 전용 `GET /api/v1/backups?role=<role>`도 있다 — Dashboard "백업 이력" 패널이
쓴다. 생성·GC는 CLI 전용이며 API에 노출하지 않는다(이 저장소의 표준 mutation
경계). **실제 role DB로 덮어쓰는 복원 CLI는 아직 없다** — scratch DB 리허설
(`rehearse-restore`)은 있다. 아래 "아직 안 된 것" 참고.

**GM-13**: manifest 하나가 손상·형식 위반·role 불일치여도 이 목록 전체를 지우지
않는다 — 그 항목만 `{"state": "unreadable", "filename", "reason"}` 행으로 격하되고
나머지 정상 manifest는 그대로 보인다(디렉터리 자체를 못 읽는 경우만 `503`).
같은 작업에서, `POST /api/v1/backups/{role}`가 시작하는 `pg_dump`는 role lock
아래에서도 `pg_stat_activity`를 먼저 물어 같은 role의 DB에 이미 pg_dump가
돌고 있으면 새 pg_dump를 시작하지 않고 거부한다 — role lock(파일 기반)은
backend 재기동에서 살아남지 못하지만 컨테이너 안 pg_dump는 계속 돌 수 있어서다.

#### transport 주기 백업 — 실패를 누가 보는가

n150에는 MTA가 없어 cron 출력은 `<root>/<role>.log`에만 남는다 — transport 저장소의 자체 cron이
2026-09-05 뒤로 아무도 모르게 멈춘 이유가 이것이다. 제품 안의 탐지는 Dashboard "백업 이력" 패널의
신선도 배지(transport 72 h, 나머지 주기 role 24 h, 1.25배를 넘으면 경고. 손으로만 뜨는 forest에는 없다)뿐인데, 배지는 **backend가
읽는 root**를 본다. backend는 `.env`의 `KTDM_BACKUP_ROOT`를 쓰고, 없으면 자기 계정의 `~/backups`다.

2026-09-28 n150에서는 그 둘이 갈라져 있다. `/etc/logrotate.d/kor-travel-docker-manager`가 없다
(installer는 같은 키로 그것을 렌더링하고, 키가 없으면 건너뛴다 — 아래 2026-09-07 기록도 그 키가
`.env`에 없다고 적는다). backend는 `ktdm-backend.service`에 `User=`가 없어 root로 돈다. 그래서
backend는 `/root/backups/<role>`을 읽고 cron은 `/home/digitie/backups/<role>`에 쓴다 — **배지가
cron dump를 보지 못해 "없음"으로 남고**, `<role>.log`는 로테이션되지 않는다.

고치는 순서 — **cron 계정이 role 디렉터리를 먼저 갖고, 그다음 `.env`의 root를 바꾼다.** backend가
cron의 root를 보기 시작하면 UI "만들기"가 cron의 자리에 쓰게 되는데, 공유 그룹이 없으면 아래 409 가드가
그것을 거절한다(아래 "UI 생성이 cron을 깨는 두 경로"). 그래서 공유 그룹은 **UI에서도 만들고 싶을 때만**
필요하다 — n150은 공유 그룹 없이 간다(단순성: 호스트 권한·crontab 환경 줄·`chgrp -R`을 늘리지 않는다):

1. 머지 커밋의 `backend/src`·`config/docker-targets.yml`·`scripts/run-standalone-backup.sh`로 cron
   사본을 맞춘다. 설치 **전**이므로 설치본이 아니라 그 커밋의 사본에서 가져온다 — 나머지 규칙은 위
   "cron은 crontab 줄이 가리키는 체크아웃" 문단과 같다.
2. **digitie로** wrapper를 한 번씩 손으로 돌린다 — `transport_dagster` → `transport`(검증 항목은
   `docs/journal.md`의 운영 절차). 그러면 `/home/digitie/backups/transport{,_dagster}`와 그 안의
   `.backup.lock`이 digitie 소유로 생긴다. `stat -c '%U:%G %a %n'`으로 확인한다. `.env`는 아직 그대로라
   이 사이의 UI 생성은 backend의 `/root/backups`에 떨어지고 cron과 무관하다.
3. 머지 커밋을 **`.env`를 그대로 둔 채** 설치하고 확인한다(`prod-deployment.md` §3 정본 설치 블록 → `pin rebind-execution` → verify).
   이제 가드가 떠 있고 backend는 아직 `/root/backups`를 본다.
4. host mutation lock(G, `/run/lock/kor-travel-docker-manager/global-mutation.lock`) 아래에서 live `.env`에
   `KTDM_BACKUP_ROOT=/home/digitie/backups` 한 줄을 넣고 **같은 커밋을 다시** 설치한다. 같은 release라
   installer는 `.env` 복사를 건너뛰고(live `.env`가 곧 그 release의 것이다) logrotate를 `su root root`로
   렌더링하고 backend를 재기동한다. 이제 root backend는
   cron의 root를 읽고(DAC를 넘는다), UI "만들기"는 cron 계정의 role 디렉터리마다 409로 거절된다 — cron은
   그대로다. 순서가 이래야 하는 이유: `.env`를 먼저 바꾸고 설치가 실패해 옛 release로 되돌리면, installer가
   그 `.env`를 **가드가 없는** release에 복사해 UI 생성 한 번이 cron을 깨는 상태가 된다. 가드 이전의 release로
   되돌릴 때는 먼저 `.env`에서 `KTDM_BACKUP_ROOT`를 뺀다.
   - **(선택) 이미 있는 role 디렉터리에 UI에서도 만들려면** 공유 그룹을 이 단계에서 **함께** 한다(`docs/prod-deployment.md` §3.x, 아래
     "공유 그룹(setgid)"): `ktdm-backup` 그룹, `/home/digitie/backups` 아래 `chgrp -R` + 디렉터리 `2770` +
     파일 `0640`, live `.env`에 `KTDM_BACKUP_SHARED_GROUP=ktdm-backup`, 그리고 digitie crontab의 백업 줄
     **위**에 같은 값의 환경 줄 하나(파일로 떠서 정확히 한 줄 추가를 확인). `ktdctl`은
     `.env`를 읽지 않으므로 crontab에 없으면 cron의 다음 실행이 role 디렉터리를 `0700`으로 되돌려 setgid를
     벗기고, 그 뒤 UI 생성이 `not a shared setgid directory`로 거부된다. installer는 logrotate를
     `su root ktdm-backup`으로 렌더링한다.
5. Dashboard "백업 이력"(또는 로그인 세션의 `GET /api/v1/backups?role=transport`)에 2의 manifest가
   보이는지, `/etc/logrotate.d/kor-travel-docker-manager`가 생겼는지 확인한다.

**UI 생성이 cron을 깨는 두 경로** — 공유 그룹이 없고 root backend와 digitie cron이 같은 root를 볼 때:

- role 디렉터리가 **없으면**(첫 cron 실행 전의 transport 둘) backend가 그것과 `.backup.lock`을
  `root:root 0700`/`0600`으로 만든다. 그 뒤 cron의 매 실행이 `_prepare_backup_root`의 `chmod`에서
  EPERM으로 죽는다(typed 오류가 아닌 `PermissionError`라 CLI는 traceback으로 끝난다). 그 role은 다시는
  cron으로 떠지지 않는데, 배지는 UI dump 덕에 transport 기준 90시간 동안 초록이다.
- **있으면**(`geo_dagster`·`concierge`·`pinvi`) root `0600` manifest가 생기고, cron의 `gc`는 그것을 읽지
  못해 그 role의 gc 전체를 매번 exit 2로 거부한다. create는 계속 성공해 배지는 초록인 채 보존 정리만
  멈추고, dump가 공용 instance PGDATA와 같은 파일시스템에 끝없이 쌓인다.

그래서 `POST /api/v1/backups/{role}`는 backend의 euid가 role 디렉터리의 소유자와 다르면 job을 시작하지
않고 **409**와 이유를 돌려준다. 공유 그룹은 **이미 있는** role 디렉터리만 면제한다 — 그때의 전제(setgid·
그룹)는 create가 따로 확인한다. role 디렉터리가 **없으면** 공유 그룹과 무관하게 부모의 소유자와 비교한다:
backend가 만든 디렉터리의 주인은 backend라 cron 계정이 그 mode를 고칠 수 없고, crontab에 공유 그룹 값이
빠지는 순간 첫 cron 실행이 EPERM이다. **role의 첫 백업은 cron 계정이 만든다.** 공유 그룹을 아예 하지
않으면 UI 생성이 거절될 뿐 cron은 깨지지 않는다. 반쯤 하면 예외가 하나 있다 — cron 계정을 그 그룹에 넣지
않으면 UI가 만든 `root:ktdm-backup 0640` manifest를 cron의 `gc`가 읽지 못한다. 그래서 공유 그룹은 전부 하거나
전혀 하지 않는다. CLI는 이 확인을 하지 않는다 — cron과
손 실행은 그 디렉터리의 주인 계정으로 도는 것이 전제다.

그 전까지(그리고 그 뒤에도 손으로) 신선도는 cron과 **같은 root**를 준 CLI로 본다:

```bash
KTDM_BACKUP_ROOT=/home/digitie/backups \
  /home/digitie/kor-travel-docker-manager/backend/ktd_venv/bin/ktdctl db-backup list transport --json
```

가장 큰 `created_at_unix`가 90시간(transport)·30시간(transport_dagster)보다 오래됐으면
`/home/digitie/backups/<role>.log`의 마지막 실행을 읽는다.

#### transport 복원 — 손으로, 공용 instance에서 superuser로

Manager에는 운영 DB를 덮어쓰는 복원 명령이 없다(아래 "아직 안 된 것"). transport 앱의 자체 복원
API도 이 dump를 받지 않는다 — 그 앱의 백업 디렉터리만 읽고 `kor-travel-transport-*.dump` 이름만 받으며
(`BACKUP_NAME_PATTERN`, transport ADR-011 전에는 `parking-radar-*.dump`), 2 GiB가 넘는 파일을 거부하고(`MAX_BACKUP_BYTES`), 명령 timeout 기본값이
120초(`BACKUP_COMMAND_TIMEOUT_SECONDS`)라 13 GB DB의 복원이 그 안에 끝나지 않는다. 그래서 공용
instance에서 superuser로 직접 복원한다. Manager dump는 superuser가 소유권·ACL을 담아 떴으므로
(`--no-owner` 없음) 같은 instance에 superuser로 복원하면 소유자(`kor_travel_transport_app`)와 GRANT가
그대로 돌아온다 — `rehearse-restore`의 카탈로그 지문 대조가 scratch DB에서 바로 그것을 증명한다.

1. 고를 dump를 검증한다: 그 role 디렉터리에서 `sha256sum -c <name>.sha256`,
   `ktdctl db-backup restore-plan transport --file <name>`, 여유가 되면 `rehearse-restore`.
2. 여유를 본다. 한 트랜잭션이라 커밋 전까지 옛 표와 새 표가 함께 있다 — database 크기 + dump +
   `max_wal_size` + 예약분(리허설과 같은 식 — D4 뒤 transport는 2026-09-29 실측으로 약 21.8 GB) 이상이어야 한다.
3. transport의 쓰기 주체(API, Dagster webserver·daemon·code-server)를 멈춘다. Manager가 띄우는
   것이 아니다 — transport 자신의 배포 사본(`/home/digitie/apps/kor-travel-transport/`, compose
   프로젝트 `kor-travel-transport`)이 띄운다. 프로젝트 이름을 명시한다 — 디렉터리 이름에 맡기면
   개명(2026-09-28) 전 배포 디렉터리에서 이미 은퇴한 옛 프로젝트를 멈추고도 성공으로 끝나고,
   진짜 쓰기 주체는 복원 내내 계속 쓴다. 멈춘 뒤 넷이 목록에 없는지 본다:

   ```bash
   cd /home/digitie/apps/kor-travel-transport
   docker compose --project-name kor-travel-transport --env-file .env.server14 \
     -f docker-compose.yml -f docker-compose.shared.yml \
     stop backend dagster-webserver dagster-daemon dagster-code-server
   docker ps --filter label=com.docker.compose.project=kor-travel-transport \
     --format '{{.Names}} {{.Label "com.docker.compose.service"}}'   # 위 네 서비스가 없어야 한다
   ```

4. dump를 컨테이너로 넣고 소유권을 넘긴다(`docker cp`는 host의 `0600` 소유권을 보존한다):

   ```bash
   docker cp /home/digitie/backups/transport/<name> kor-travel-shared-postgres:/tmp/restore-transport.dump
   docker exec --user root kor-travel-shared-postgres chown postgres:postgres /tmp/restore-transport.dump
   ```

5. 한 트랜잭션으로 복원한다 — 실패하면 아무것도 바뀌지 않는다. `--no-owner`·`--no-acl`을 붙이지
   않는다(붙이면 다시 만든 객체가 전부 `shared_admin` 소유·GRANT 없음이 되어 앱 role이 자기 표를
   못 쓴다):

   ```bash
   docker exec --user postgres kor-travel-shared-postgres pg_restore --username shared_admin \
     --port 11000 --dbname kor_travel_transport --clean --if-exists --single-transaction \
     --exit-on-error /tmp/restore-transport.dump
   ```

6. `docker exec kor-travel-shared-postgres rm -f /tmp/restore-transport.dump`, 쓰기 주체를 다시
   띄우고(3의 명령에서 `stop`을 `start`로) 앱 health와 alembic head를 확인한다.

`transport_dagster`도 같다(`--dbname kor_travel_transport_dagster`, Dagster webserver·daemon을 멈춘
뒤). `--clean`은 dump에 있는 객체만 지운다 — dump 뒤에 새로 생긴 표는 남는다. **이 절차는 n150에서
아직 실행해 보지 않았다** — 증명된 것은 scratch DB 리허설까지다.

#### `offbox-sync` — 백업과 pin registry 보존본을 원격 호스트로 옮기고 재검증한다 (GM-08)

로컬 백업만으로는 호스트 디스크 유실에서 살아남지 못한다. `runtime-pins.json`과
그 옆의 `runtime-pins.<digest>.json` 보존본(= `pin rollback`의 유일한 소스, git
밖)도 같은 문제를 안고 있다(ADR-40 트레이드오프가 이미 자인한 공백). `offbox-sync`는
설정된 원격 호스트에 `rsync`로 옮기고, 원격에서 `sha256sum -c`로 다시 확인한다.

```bash
export KTDM_OFFBOX_HOST=backup-vault.example         # 미설정이면 동기화는 비활성
export KTDM_OFFBOX_USER=ktdm-sync
export KTDM_OFFBOX_REMOTE_ROOT=/srv/ktdm-offbox
export KTDM_OFFBOX_SSH_KEY=/etc/ktdm/offbox-sync-key  # 생략하면 기본 SSH 설정을 쓴다
export KTDM_OFFBOX_PORT=22                            # 생략하면 22

sudo -n backend/.venv/bin/ktdctl offbox-sync run --json
sudo -n backend/.venv/bin/ktdctl offbox-sync status --json   # root 불필요, 마지막 결과만 읽음
```

- pin registry 파일은 root `0600`이라 `run`은 root 실행을 요구한다. `status`는 상태
  파일이 `0644`라 root가 필요 없다.
- role마다 독립적으로 진행한다 — 한 role의 rsync/검증 실패가 나머지를 막지 않는다.
  `--skip-pin-registry`로 백업만 돌릴 수도 있다.
- `.dump` 파일은 백업 생성 시점에 이미 만든 `.dump.sha256` sidecar를 그대로 신뢰해
  원격 검증에 쓴다 — 매 동기화마다 수십 GB 백업을 다시 로컬에서 해시하는 비용을
  피한다. sidecar가 없는 작은 파일(manifest, pin registry JSON)만 즉석에서
  스트리밍 해시한다.
- 결과는 `KTDM_BACKUP_ROOT/.offbox-sync-status.json`(`0644`)에 남고, 읽기 전용
  `GET /api/v1/backups/offbox-sync-status`로 Dashboard "백업 이력" 패널에도 보인다.
  트리거는 위 CLI 전용이다 — API에 mutation 라우트를 두지 않는다(표준 mutation 경계).
- `scripts/run-offbox-sync.sh`가 `scripts/run-standalone-backup.sh`와 같은
  wrapper 관례로 이미 있다. **root** crontab에 걸어야 한다(pin registry가 0600).
  03:15/03:30/03:55 role 백업 생성 cron과 겹치면 `_role_lock`이 거부하므로 그
  창을 피한다(예: 04:45). 어느 host에 어떤 주기로 걸지는 운영자가 결정한다 —
  목적지·자격증명이 환경마다 달라 이 저장소가 기본값을 강제하지 않는다.
- `--delete`를 쓰지 않는다 — 로컬 `gc`가 지운 오래된 백업도 원격에는 남는다.
  off-box 사본의 존재 이유가 재해 복구 보험이므로, 로컬에서 이미 지워진 자료를
  원격에서까지 따라 지우면 그 보험 가치가 줄어든다.

### 아직 안 된 것

- **실제 role DB로 덮어쓰는 파괴적 복원 CLI가 없다.** `rehearse-restore`가 백업이
  scratch DB에 실제로 복원됨을 증명하지만, 운영 DB 자체를 되돌리는 경로는 writer
  정지/재기동 절차 설계가 필요해 오너가 의도적으로 로드맵 뒤로 미뤘다
  (`docs/general-mgmt-audit.md` GM-07 검증 노트). map은 여전히 kor-travel-map
  `docs/backup-restore.md` §8.1 수동 절차가 정본이고, geo·concierge·pinvi는 각
  프로젝트 alembic migration을 타야 한다(§ "복원" 참고).
- **backend와 cron의 백업 root가 n150에서 갈라져 있다(2026-09-28).** live `.env`에
  `KTDM_BACKUP_ROOT`가 없어 root로 도는 backend는 `/root/backups`를, cron은
  `/home/digitie/backups`를 쓴다 — 신선도 배지가 cron dump를 못 보고 cron 로그가 로테이션되지
  않는다. 운영 쪽 해소는 위 "transport 주기 백업 — 실패를 누가 보는가"의 순서다. 코드 쪽 후속:
  지금 화면은 backend가 **어느 root를** 읽었는지 말하지 않아, 배지가 "없음"일 때 "백업이 안
  돈다"와 "다른 곳을 본다"를 구별할 수 없다 — 목록 응답과 배지에 그 경로를 싣는 것이 후속이다.
- **off-box 동기화를 실제로 cron/systemd timer에 거는 것은 운영자 몫이다.**
  `scripts/run-offbox-sync.sh` wrapper와 목적지 env 관례는 있지만, 이 저장소는
  어떤 host에도 자동으로 걸지 않는다 — 설정 없이는 아무 일도 일어나지 않으므로,
  env만 선언하고 wrapper를 crontab에 걸지 않으면 이 기능은 방치된 상태로 남는다.
  Dashboard의 "설정됐지만 아직 실행한 적이 없습니다" 배지가 이 상태를 알린다.
- 위 실측 표의 수치는 **일 1회가 가능하다**는 것만 보여준다. Map 쪽 최종 주기화
  여부는 kor-travel-map #148이 소유하며, 이 wrapper는 Map role을 주기 실행하지 않는다.

### 복원 리허설 실측 기록 (2026-09-07)

Map 원장 `T-VN-H49-{GEO-DAGSTER,CONCIERGE,PINVI}`의 마지막 해제 조건이 "복원 리허설
1회와 그 기록"이었다. 기록 위치는 소유자 판정으로 **이 runbook**이다 — Map
`docs/backup-restore.md`가 "n150 운영 backup은 Docker Manager runbook이 정본"이라고
스스로 위임하고 있어 그 위임을 따른다.

**리허설이 그동안 한 번도 성공한 적이 없었다.** `docker cp`가 host 파일의 소유권을
보존하는데(백업은 `root:root 0600`) `pg_restore`는 컨테이너 안 `postgres`(uid 999)로
돈다 — 넘겨받지 못한 파일을 읽으려 했다. 모든 백업이 root 0600이라 role을 바꿔도
결과가 같았다. copy-in 직후 소유권을 복원 유저에게 넘기도록 고친 뒤 아래를 얻었다
(모드 `0600`은 그대로 두고 소유자만 바꾼다).

| role | backup | 리허설 | alembic head | 복원 크기 |
|---|---|---|---|---|
| `pinvi` | 기존(2026-08-25) | `verified: true` | `20260821_0061` | 12,104,163 B |
| `geo_dagster` | 이번에 생성 | `verified: true` | `29b539ebc72a` | 59,847,139 B |
| `concierge` | 이번에 생성 | `verified: true` | `20260901_0029` | 78,918,115 B |

셋 다 scratch DB로 복원해 schema revision·크기를 확인하고 정리했다. **운영 DB는
건드리지 않았다.** `pinvi`는 `HEAD_MISMATCH`(백업 시점 `20260821_0061` vs 현재
`20260824_0101`)를 비차단 finding으로 냈다 — 복원하면 코드가 기대하는 schema보다
과거로 돌아간다는 뜻이고, 리허설 자체의 성립을 막지는 않는다.

**함께 드러난 것 — 이 host에 예약 백업이 없다.**

`geo_dagster`와 `concierge`는 백업이 **0건**이어서 `create`가 선행해야 했다. 확인해
보니 원인이 있다:

- `crontab -l`(root) → `no crontab for root`
- backup systemd timer 없음(`dpkg-db-backup.timer`는 Debian 자체 기능이다)
- `/etc/logrotate.d/`에 kor-travel 항목 없음 — `/opt/kor-travel-docker-manager/.env`에
  `KTDM_BACKUP_ROOT`가 없어 trusted installer의 백업 logrotate 설치가 건너뛰어졌다
- 백업이 있는 role은 `map_application` 1건, `map_dagster` 1건, `pinvi` 2건뿐이고
  전부 수동 생성분이다

즉 "주기 백업이 최근 성공과 bounded retention으로 수렴한다"는 전제는 **수렴할 대상이
돌지 않는 상태**다. 이 축은 Map `T-VN-H49-OFFBOX`가 소유한다(목적지 호스트·계정·ssh
키가 운영자 몫이고, 그 뒤 env 4개와 root crontab 한 줄이다).

## Weather API의 HTTP 생존 점검

Weather API 이미지는 먼저 Common의 kortravelcommon.http_health CLI를 포함해야 한다.
이 선언은 이미지에 모듈을 설치하지 않으며 구 이미지의 module missing은 unhealthy다.
python -I -m kortravelcommon.http_health --port <API 포트> --timeout-seconds 3은
IPv4 loopback의 /health에 GET 한 번을 보내 완전한 2xx 헤더만 수용한다.
redirect·401/503·잘못된 헤더·시간 초과는 실패이며 proxy·재시도·본문 검증은 하지 않는다.
데이터 최신성·DB/provider readiness나 복구 동작을 보장하는 점검은 아니다.

API command의 listen 포트, 포트 매핑, probe는 모두 KOR_TRAVEL_WEATHER_API_PORT에서
유도하고 개발 기본값은 그대로다. 별도 운영 override가 있으면 세 값이 같아야 한다.
Docker timeout은 Python 시작 비용을 포함한 12초, HTTP 내부 예산은 3초다.
주기는 승인된 3배 점검 주기인 90초를 유지하고 retries는 4다. 명목 실패 창은 360초다.
실제 탐지 시간은 probe 실행 시간·Docker scheduling·기존 start period에도 의존하므로
정확히 360초라는 보장이 아니다. start period와 다른 서비스·Geo 튜닝은 바꾸지 않는다.

운영 단일 표본은 빈 Python 2.454초/CPU 0.507초, urllib probe 9.693초/CPU 2.910초,
Common CLI 7.789초/CPU 1.520초였다. urllib import 5.644초와 HTTP200 0.547초가
관측되어 HTTP만의 문제가 아님을 확인했다. 통제된 전후 실험이나 절감률은 아니며
12초도 모든 CPU 포화에서 성공을 보장하지 않는다. 이 제품 변경의 운영 적용·native health·
live API/UI 및 같은 workload의 효과 확인은 별도다. healthy 판정 기준을 완화하지 않는다.


## code-server의 순수 조회 상태 확인 도입

Weather·Geo의 Manager 선언은 `python -I -m kortravelcommon.grpc_health <서비스의 -p 포트> --check live`를
exec 형식으로 호출한다. 기존 Python 격리 모드(`-I`)를 유지해 작업 디렉터리와 `PYTHONPATH`를 점검 모듈 검색에 쓰지 않는다. Common의 `kor-travel-common[grpc-health]` extra가 포함된 소비 이미지가 먼저 필요하다.
공통 모듈이 없는 구 이미지에 이 선언부터 적용하면 module missing으로 unhealthy가 된다.
먼저 각 소비 이미지에 `kortravelcommon.grpc_health`와 `grpc_health.v1`이 설치되어 있는지 확인하고,
이미지의 live CLI 호출을 별도로 검증한 후 Manager 선언을 적용한다. 선언 적용만으로
운영 이미지·컨테이너가 바뀌었다고 판정하지 않는다. Transport는 외부 프로젝트가 자기
Compose를 소유하므로 별도 소비 이미지 pin·healthcheck 변경이 필요하며 이 변경에 포함되지 않는다.
기존 external cutover는 legacy sibling probe 계약을 유지한다. 이후 Transport CLI 전환 시 그
계약도 함께 맞춰야 한다.

live는 proxy의 DagsterApi SERVING만 조회하며 정의 로딩·DB 준비·worker·sensor의 실행/복구를 보장하지 않는다.
이 두 서비스의 healthcheck에서는 기존 PID 1 종료와 orphan run의 DB reaper를 분리한다.
따라서 자식 정의 오류·실행 정지 상태가 live 성공과 동시에 존재할 수 있고, unhealthy만으로
Docker가 자동 재시작하지도 않는다. 기존 Dagster run monitoring과 실패 재시도 센서는
별도 실행/복구 경계로 유지되며 모든 장애를 자동 복구한다고 확대 해석하지 않는다.
새 watchdog·재시작 체계는 추가하지 않는다. 다른 서비스의 기존 probe와 restart 정책,
healthcheck 주기·timeout·retry·기동 유예, 공유 instance 동시성은 그대로다.

운영 효과는 아직 입증하지 않았다. CPU 포화 관측과 단일 CLI의 12초 timeout만으로
이 변경의 CPU·지연 개선을 주장할 수 없다. 동일 workload에서 변경 전후 probe CPU·종료시간,
수집 신선도와 오류를 비교해야 하며, 주기 분산/60초 주기 실험은 별도 후속 판단이다.

## 상태 점검 간격 정합

서비스별 승인 간격과 적용 경계는 [배포 상태 점검 간격 정합](health-cadence.md)을 따른다. 기존 Test와 readiness 계약은 유지하며, Compose 파일 저장만으로 실행 중인 healthcheck가 바뀌었다고 판단하지 않는다.


### PinVi 지도 공개 키의 빌드 전달

pinvi-web의 NEXT_PUBLIC_VWORLD_API_KEY는 같은 이름의 정본 환경 변수에서 build arg로 전달한다. PinVi Dockerfile의 build/runtime ARG·ENV가 이를 소비한다. raw/resolved provenance 검증은 이 인자를 포함한 정확한 집합을 요구하며, 다른 key 원천으로 대체하지 않는다. 설치·공식 재구축 후 새 image와 실제 공개 지도까지 별도로 확인한다. [범위와 회귀](pinvi-vworld-build.md).

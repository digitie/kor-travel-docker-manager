# 공용 Dagster host 버전 올리기

공용 daemon·webserver·storage migrate는 이미지 하나(`docker/dagster-host/`)를 쓴다. 이 문서는 그 이미지의 Dagster를 올리고 되돌리는 순서의 정본이다.
이미지 빌드와 운반 명령은 [prod-deployment.md](prod-deployment.md) §8.2에 있다.

## 규칙

- **host를 먼저, 앱을 나중에 올린다.** webserver 상태 점검은 앱의 Dagster가 host보다 높으면 실패한다. 되돌릴 때는 반대로 앱을 먼저 내린다.
- 앱은 host와 같은 minor이면서 host보다 높지 않은 버전이어야 한다. `scripts/dagster-shared-cutover.sh`도 이 규칙으로 앱 이미지를 받는다.
- Manager는 바꾸기 전에 두 버전을 읽고, 앱이 host보다 높으면 멈춘다. 버전을 읽지 못해도 멈추고, 건너뛰는 옵션은 없다.
  - **앱을 올릴 때**: 앱의 코드 서버를 만드는 Manager 명령은 모두 새 이미지를 떠 있는 host와 비교한다(`apply-core-candidate`와 그 plan, `activate-concierge`, `ensure`, 화면의 재생성, `rebuild-pinned`).
  - **host를 바꿀 때**: `dagster-plane converge`(`--dry-run` 포함), `ensure dagster`, plane을 다시 만드는 `rebuild-pinned`가 붙은 앱 전부를 새 host와 비교하고, 먼저 내려야 할 앱의 이름을 알린다.
  - 앱 버전은 코드 서버 컨테이너의 이미지에서 읽는다. 앱이 꺼져 있어도 읽으므로 host를 고치는 일을 막지 않는다. 다른 서버로 옮겼거나 그만 쓰는 앱의 꺼진 컨테이너가 남아 있으면 그것도 비교한다. 거부 문구에 나온 컨테이너를 지우고 다시 한다.
  - **비교를 건너뛰는 경우는 둘이다.** (1) 상대 컨테이너가 없을 때: 앱의 코드 서버 컨테이너나 host 컨테이너가 없으면 나중에 만드는 쪽이 비교한다. (2) 그 명령이 이미지를 새로 빌드할 때: 아직 읽을 이미지가 없다. 운영 서버는 빌드하지 않으므로 (2)는 개발 PC에서만 생긴다.
  - 버전을 읽지 못하면 까닭을 함께 알린다. "이미지가 없음"이면 이미지를 옮기고, "다시 시도한다"가 붙은 Docker 오류나 시간 초과면 같은 명령을 다시 하고, "정식 버전 형식이 아님"이면 앱 이미지를 고친다.
  - 읽은 버전은 같은 명령 안에서 기억하므로 서비스를 멈춘 뒤에는 점검용 컨테이너를 다시 띄우지 않는다. 이미지와 컨테이너를 찾는 가벼운 조회는 남고, 실패하면 그때도 거부한다. `rebuild-pinned`가 이렇게 중간에 실패하면 Map과 PinVi가 멈춘 채 끝난다. [같은 명령을 다시 돌려](prod-deployment.md) 되살린다(§8.1의 5번).
  - 점검용 컨테이너는 대개 저절로 지워진다. 남아 있으면 `docker ps -a --filter name=ktdm-dagster-version-`으로 찾아 그것만 `docker rm -f`로 지운다.
  - `rebuild-pinned`는 이번에 띄울 host와 비교한다. host와 Map·PinVi를 함께 올리거나 내리는 것은 막지 않는다. `rotate-pinned-pair`와 `pin rollback`은 기록만 바꾸므로 비교는 그 뒤의 `rebuild-pinned`가 아무것도 멈추기 전에 한다.
  - Manager는 "host보다 높은가"만 본다. minor가 같은지는 위 규칙대로 사람이 정한다.
- 올리기 전에 storage schema가 바뀌는지 본다. 새 alembic revision이 있으면 이 문서의 되돌리기를 쓸 수 없고, DB 백업과 복원 순서를 따로 정해야 한다.

## Common 1.12.0 → 1.19.1

기존 ec7527b8e90e8b12에서 6334b30e7c60efd1로 바꾼다. Python, Dagster, SQLAlchemy와 Common 이외 71개 잠금은 같다.
daemon 풀과 webserver 설정은 유지한다. 실행 모듈 다섯 개가 같으므로 성능 개선을 전제하지 않는다.

1. [순서](#순서)에 따라 두 아키텍처 이미지를 먼저 준비하고 이전 Manager와 이미지를 보존한다.
   한 서버씩 작업한다. 실행 중이거나 대기 중인 run, 처리 중인 tick, 겹치는 배포와 임박한 일정이 있으면 미룬다.
2. dry-run에서 모든 이미지가 ready이고 상시 대상이 daemon과 webserver뿐이어야 한다.
   승인 후 converge는 storage migrate를 먼저 한 번 실행한다. 새 migration은 없지만 이 단계가 실패하면 진행하지 않는다.
3. 두 서비스의 건강, 코드 위치와 일정·센서 상태, 다음 tick과 run의 중복·누락, 신선도를 대조한다.
   불일치나 부분 교체 시 후속 전환을 중단하고 아래 [순서](#순서)의 복구 절차를 따른다.
   이전 Manager 설치, pin rebind-execution, dry-run 확인, converge 순으로 되돌리고 같은 검사를 반복한다.

## Python 3.12 → 3.14

Dagster 1.13.35와 나머지 패키지는 그대로 두고 host의 Python과 Common만 바꾼다. Common은 1.12.0이고, 이 이미지가 쓰는 모듈은 1.11.0과 같다.

- **일곱 앱이 모두 3.14로 배포된 뒤 바꾼다**(2026-12-24에 끝났다). host와 앱은 gRPC로 이야기하므로 Python이 달라도 돌지만, 원인을 찾기 쉽게 한 번에 하나만 바꾼다.
- Manager는 앱과 host의 Dagster 버전만 비교한다. 이번에는 같으므로 어느 순서로 바꾸거나 되돌려도 막지 않는다. 순서는 사람이 지킨다.
- **이 변경이 든 Manager를 설치하면 새 이미지가 정본이 된다.** 그때부터 `rebuild-pinned`는 host까지 함께 바꾸고, 새 이미지가 서버에 없으면 배포를 거부한다.
  그래서 이미지를 먼저 두 서버에 옮기고, 설치와 교체를 이어서 한다.
- 되돌릴 때 쓰는 이전 Manager 릴리스는 바로 앞 것 하나만 서버에 남는다. host를 되돌려도 다른 기능이 함께 사라지지 않게, 먼저 병합된 변경은 따로 설치해 둔다. 하루를 지켜보는 동안에는 Manager를 또 설치하지 않는다.
- storage migration이 없다. 켜고 끈 일정과 센서, 센서 커서는 DB에 있으므로 그대로 남는다.

순서는 아래 [순서](#순서)와 같다. 바꾸기 전에 다음 셋을 적어 두고, 바꾼 뒤와 되돌린 뒤에 같은지 본다.

1. 코드 위치마다 켜진 일정과 센서의 이름
2. 두 컨테이너의 상태 점검
3. 다음 일정 하나와 센서 tick 하나의 결과

**되돌리기**는 이전 Manager 릴리스를 다시 설치하고 `pin rebind-execution`, `converge --confirm`을 차례로 한다. 앱은 3.14인 채로 둔다. DB도 그대로 둔다.
이전 host 이미지(`97579da91d9b2d3d`)는 두 서버에서 하루치 일정을 문제없이 돌 때까지 지우지 않는다.

**2026-12-24에 두 서버를 모두 바꿨다.** amd64 서버를 먼저 하고, 확인한 뒤 arm64 서버를 했다. 화면과 GraphQL은 amd64에서 약 8초, arm64에서 약 44초 응답하지 않았다.
두 컨테이너의 상태 점검이 통과했고, 켜진 일정과 센서가 바꾸기 전과 같았다. 일곱 앱 모두 정기 run이 새 host로 끝까지 성공했고, 확인한 시간 동안 실패한 run은 없었다.

## 1.13.24 → 1.13.35

| 항목 | 결과 |
|---|---|
| storage migration | 새 revision이 없다(head `29b539ebc72a` 그대로). 되돌릴 때 DB를 내리지 않는다 |
| 함께 바뀌는 패키지 | dagster 계열, dagster-postgres 0.29.35, SQLAlchemy 2.0.59, kor-travel-common 1.11.0. 나머지 잠금은 같다. backend의 Common 사본과 화면은 1.10.0 그대로다 |
| 새 run 상태 | `SUSPENDED`가 생겼지만 1.13.35에서는 아무것도 이 상태를 쓰지 않는다(`suspended_runs` 설정은 기본이 꺼짐). 보존 정리는 끝난 상태로 보지 않고 남긴다 |
| 보존 정리 SQL | `delete_run`, `delete_events`와 표 정의가 1.13.24와 같다. 검토한 버전 표시만 올렸다 |
| 설정 파일 | `dagster.yaml`, `workspace.*.yaml`, `gateway.conf`는 바꾸지 않는다. run 큐 설정의 정의도 같다 |
| daemon 보호 코드 | `docker/dagster-host/daemon.py`가 감싸는 호출은 그대로다 |

### 올리기 전에

1. 앱 배포 스크립트가 host와 **정확히 같은** 버전만 받으면 "같은 minor, host 이하"로 먼저 바꾼다. 그대로 두면 host를 올린 뒤 그 앱은 1.13.35로 올릴 때까지 배포도, 옛 이미지로 되돌리기도 거부된다.
   고칠 곳은 kor-travel-transport와 kor-travel-forest의 `scripts/deploy-prod-remote.sh`다.
   **고친 커밋이 든 앱 release를 그 서버에 먼저 배포한 다음 host를 올린다**(transport는 arm64 서버, forest는 amd64 서버).
   host를 올린 뒤에는 그보다 앞선 앱 커밋으로 되돌릴 수 없다. 옛 검사가 거부한다. 꼭 되돌려야 하면 host를 먼저 내린다.
2. 두 아키텍처 이미지를 WSL에서 만든다. amd64와 arm64 각각에서 아래 "섞어 띄우는 시험"을 통과해야 한다.
3. 지금 떠 있는 host 이미지의 태그를 적고, 되돌리기가 끝날 때까지 지우지 않는다. 지금 설치된 Manager 릴리스도 남겨 둔다.
   그동안 서버에서 `docker system prune --all`을 쓰지 않는다. 쓰지 않는 이미지로 보고 되돌릴 host 이미지까지 지운다.
4. 앱을 이어서 올린다면 그 앱의 지금 이미지를 tar로 따로 보관한다. Map과 PinVi는 pinset digest도 적는다. 배포가 확정되면 이전 이미지의 태그가 지워져
   `--prebuilt-only`로 되돌릴 수 없다.
5. 두 버전이 섞여 도는 동안에는 `dagster.yaml`의 `suspended_runs`를 켜지 않는다. 옛 버전은 새 상태 `SUSPENDED`를 모른다.

### 순서

한 번에 한 서버씩 한다. 첫 서버가 하루치 일정을 문제없이 돈 뒤 다음 서버로 간다.

1. 새 이미지를 서버로 옮긴다(`dagster_host_image.py load`).
2. 새 Manager를 설치하고 [설치 뒤 확인](prod-deployment.md)의 `pin rebind-execution`까지 한다. 이때 떠 있는 컨테이너와 화면은 바뀌지 않는다.
   **설치한 뒤 4번을 마칠 때까지 host를 함께 바꾸는 명령을 쓰지 않는다.** `rebuild-pinned`, `rollback-pinvi`, `ensure dagster`, 그리고 화면에서 daemon이나 webserver를 재생성하는 것이다.
   화면의 재생성은 고른 한쪽만 바꾸고 storage migrate도 돌리지 않는다.
3. `ktdctl dagster-plane converge --dry-run`에서 `images`가 모두 `ready`이고, 바뀌는 것이 daemon과 webserver뿐인지 본다.
4. 도는 run이 없고 다음 일정까지 여유가 있을 때 `converge --confirm`을 **서버의 tmux 안에서** 돌린다. ssh가 끊겨 도중에 멈추면 아래 "끊겼을 때"를 따라야 한다. 이 명령은 새 이미지의 storage migrate를 먼저 한 번 돌리고, 성공하면 daemon과 webserver만 다시 만든다. 이번 버전은 새 migration이 없어(두 버전 모두 head `29b539ebc72a`) DB가 바뀌지 않는다.
   도는 run이 없을 때 하는 까닭은, StartRun을 보내기 직전에 daemon이 멈추면 그 run이 10분 뒤 시작 시간 초과로 실패하기 때문이다.
   migrate는 옛 daemon과 webserver가 떠 있는 채로 돈다. 올릴 때와 되돌릴 때 모두 그 상태에서 성공하는지 아래 시험이 본다.

   | converge 결과 | 뜻과 할 일 |
   |---|---|
   | 이미지·앱 버전 확인이나 storage migrate에서 거부 | 아무 컨테이너도 바뀌지 않았다. 원인을 고치고 다시 한다 |
   | `failed`(종료 코드 2), compose가 컨테이너를 만들다 실패 | daemon과 webserver 가운데 한쪽만 바뀌었을 수 있다. 아래 "끊겼을 때"처럼 이름과 상태부터 본다 |
   | `recreated_not_healthy`(종료 코드 2) | 새 컨테이너가 이미 떠 있다. 스스로 되돌리지 않는다. 로그를 보고 고치거나 아래 되돌리기를 한다 |
5. 확인한다: 두 컨테이너 healthy, 코드 위치 수와 켜진 일정·센서 수가 전과 같음, 다음 일정 하나와 센서 tick 하나 성공, webserver의 `version`이 1.13.35.
6. 앱은 그 뒤 저장소마다 따로 올린다. 급하지 않다.

앱을 같은 날 올릴 때도 순서는 같다. 5번 확인이 끝난 뒤에 앱을 배포한다. 이때는 하루를 기다리는 대신 5번의 일정과 센서를 앱마다 하나씩 본다.

**멈추는 시간**: converge는 2~3분 걸리고, 그 가운데 화면과 GraphQL이 응답하지 않는 시간은 약 30초다(2026-12-23 다른 host 이미지로 바꿀 때 잰 값). 앱의 코드 서버와 API는 멈추지 않는다.
도는 run은 코드 서버 안에서 계속 돈다. 그 사이에 돌아온 일정은 daemon이 뜬 뒤 실행한다. 한 일정의 예정 시각이 두 번 이상 지났으면 마지막 것만 실행한다(partition이 없는 일정, 두 버전 같음).

### 끊겼을 때

`converge --confirm`이 컨테이너를 바꾸다 끊기면, 옛 컨테이너는 멈춘 채 남고 새 컨테이너에는 `<12자리>_<이름>`이 붙을 수 있다. 다시 돌려도 임시 이름 그대로 떠서 Manager가 찾지 못한다.

1. `rebuild-pinned`를 돌리지 않는다. 멈춘 daemon을 일부러 멈춘 것으로 보고 webserver만 바꾼 뒤 성공으로 끝낼 수 있다. 그러면 일정이 돌지 않는다.
2. `docker ps -a --filter name=kor-travel-dagster-`로 이름과 상태를 본다.
3. daemon과 webserver 가운데 **멈춘 것과 임시 이름이 붙은 것만** `docker rm -f`로 지운다. 앱의 코드 서버와 DB는 지우지 않는다. 일정과 센서의 상태는 DB에 있다.
4. `converge --confirm`을 다시 돌리고, 두 컨테이너가 바른 이름으로 떠 있는지 본다.

### 되돌리기

1. 그 서버의 앱들이 쓰는 버전을 본다. 하나라도 되돌릴 host보다 높으면 2번부터 한다.
   3번의 `converge`도 같은 것을 보고 멈춘다. 다만 **되돌아갈 Manager 릴리스에 이 검사가 들어 있을 때만** 그렇다. 그보다 앞선 릴리스로 되돌릴 때는 아래 명령으로 직접 본다.

   ```bash
   curl -fsS http://127.0.0.1:11002/graphql -H 'Content-Type: application/json' \
     -d '{"query":"{version workspaceOrError{... on Workspace{locationEntries{name locationOrLoadError{... on RepositoryLocation{dagsterLibraryVersions{name version}}}}}}}"}' | python3 -m json.tool
   ```

2. 1.13.35로 올린 앱이 그 서버에 있으면 **먼저** 그 앱을 1.13.24 이미지로 되돌린다. host만 내리면 webserver가 unhealthy가 된다.
3. 이전 Manager 릴리스를 다시 설치하고 그 revision으로 `pin rebind-execution`을 한 뒤 `converge --confirm`을 돌린다. compose의 이미지 태그가 이전 것으로 돌아간다.
   서버에는 지금과 직전 릴리스만 남는다. 올린 뒤 Manager를 한 번 더 설치했다면 옛 릴리스가 없으므로 그 revision의 wheel을 다시 만들어 설치한다.
4. DB는 그대로 둔다. 새 host가 남긴 run을 옛 host가 읽는다(아래 시험).

## 섞어 띄우는 시험

`scripts/dagster-version-mix/mix_live.py`가 일회용 PostgreSQL 18, 실제 host 이미지, 작은 앱 코드 서버(`defs.py`)를 띄우고 다음을 차례로 본다.
사용법은 파일 머리에 있다. 개발 PC의 WSL에서만 돌린다.

| 단계 | 조합 | 보는 것 |
|---|---|---|
| 1 | 옛 host + 옛 앱 | 기준 |
| 2 | 새 host + 옛 앱 | storage 정의가 그대로인지, 전환 전부터 돌던 run이 끝나는지, 코드 서버 재적재와 재생성 뒤 다시 붙는지 |
| 3 | 새 host + 새 앱 | 앱을 올린 뒤에도 같은지 |
| 4 | 앱, host 순서로 되돌림 | storage가 그대로이고 새 host가 남긴 run을 읽는지 |
| 5 | 옛 host + 새 앱 | 새 앱의 Dagster가 더 높으면 webserver 상태 점검이 막는지. 같으면 그대로 도는지 |

단계가 바뀔 때마다 화면에서 켜고 끈 일정과 센서가 그대로이고 센서 커서가 이어지는지 본다.
1~4단계(두 이미지의 Dagster가 같으면 5단계도)마다 run 하나, 이벤트와 로그 읽기, 재시도, 실패, pool, asset, 멈추기, schedule tick, sensor tick(실행과 건너뜀), 두 컨테이너의 상태 점검을 함께 본다.

2026-12-23에 amd64의 정식 이미지(`kor-travel-dagster-host:97579da91d9b2d3d`)로 56개를 모두 통과했다. arm64 정식 이미지로도 같은 날 56개를 모두 통과했고,
Geo, Weather, Transport의 arm64 이미지를 새 host에 붙인 시험에서도 실패가 없었다.

앱 역할은 작은 시험용 코드다. 그래서 같은 날 Concierge, Map, PinVi, forest의 1.13.24 이미지를 옛 host, 새 host, 되돌린 host에 차례로 붙여 비교했다.

- 세 단계 모두 네 앱이 연결되고 두 컨테이너의 상태 점검이 통과했다. job, asset, 일정, 센서 목록도 같았다.
- 일정과 센서 74개의 미리 평가 가운데 73개가 처음부터 같았다. PinVi의 `pinvi_outbox_watch_schedule`은 같은 job의 run이 돌고 있으면 건너뛰므로 처음과 달랐다. run이 있을 때와 없을 때를 맞춰 두 host에 물으면 답이 같았다.
- 앱 DB와 외부 접속이 없는 환경이라 job이 성공하는 것은 보지 못했다. 센서 4개는 두 host에서 똑같이 오류였고, Concierge job은 실행 설정이 필요해 띄우지 못했다. 교체한 뒤 앱마다 실제 run이 끝나는지 확인한다.

1.13.35로 올린 앱의 코드와 의존성은 그 앱을 올리는 PR에서 확인한다.

### Python 3.14 이미지의 결과

2026-12-24에 정식 이미지(`kor-travel-dagster-host:ec7527b8e90e8b12`)와 옛 이미지(`97579da91d9b2d3d`)로 같은 시험을 했다. 다섯 단계 모두 Dagster는 1.13.35다.

- 시험용 앱: 3.12와 3.14 host에 3.12와 3.14 앱을 붙이고 되돌리는 72개. amd64와 arm64(에뮬레이션) 모두 통과했다. arm64의 첫 실행은 마지막 단계에서 2개가 실패했다. 코드 서버를 다시 만들 때 끊긴 run이 `STARTED`로 남아 동시 실행 자리를 차지한 탓이고, 시험이 그 run을 치우게 한 뒤 처음부터 다시 돌렸다.
- 실제 앱: 일곱 앱의 이미지를 옛 host, 새 host, 되돌린 host에 차례로 붙였다. amd64에서 Concierge, Map, PinVi, forest의 일정과 센서 83개, arm64에서 Geo와
  Transport의 35개, Weather의 27개를 미리 평가했다. 정의와 평가 결과가 세 host에서 모두 같았다. forest 센서 하나는 결과에 적는 시각만 달랐다.
  일회성으로 확인한 것이라 스크립트는 저장소에 없다.
- 시험용 앱의 "재시도"는 op의 `RetryPolicy`다. daemon이 하는 자동 재시도, run 실패 감지기, 상한 대기, 최대 실행 시간, 시작 시간 초과는 이 시험에 없다. 리뷰에서 amd64 정식 이미지로 따로 28개를
  돌려 3.12 → 3.14 → 3.12 전환 중에도 같은지 확인했다.
- migrate가 도는 동안의 상태 점검은 금방 끝나 한 번만 찍혔다. 내내 정상이라는 근거로는 약하다.
- 앱 DB와 외부 접속이 없는 환경이라 일부는 "연결 실패로 건너뜀"끼리 같았다. 실제 run은 교체한 뒤 앱마다 확인한다.

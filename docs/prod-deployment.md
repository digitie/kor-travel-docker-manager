# 운영(prod) 배포 가이드

> **ADR-51(2026-09-26) 이후 배포는 마이그레이션 전진이다.** `rebuild-pinned`는 DB를 보존하고
> 멱등 one-shot으로 head까지 올린다. 같은 pair는 수렴만 하고, DB를 지우는 길은
> `rebuild-pinned --restart --reason "..." --confirm` 하나다. 영속 상태는 state root의
> `deploy-status.json`(in_progress/committed) 하나이며 v8 journal은 더 쓰지 않는다.
> `deploy-status.json`이 없는 호스트는 기준선 없는 전체 경로를 한 번 돈다 — 남아 있는 v6
> manifest·v8 journal을 넘겨받지 않는다(carry-over 없음, ADR-51 B3).
> 아래의 파기형·journal·resume 서술은 그 이전 설계의 기록이다.

이 문서는 `kor-travel-docker-manager`를 운영 호스트에 배포·실행하는 절차를 다룬다. **민감한 접속
정보(호스트 IP, SSH 계정, 도메인)는 이 문서에 적지 않는다.** 실제 값은 gitignore된
`docs/prod-access.local.md` / 루트 `.env` / `frontend/.env.production` 에만 둔다.

## 1. 작업 원칙

- 운영 환경에서의 모든 작업(배포, docker-manager 실행, 컨테이너 관리, 검증)은 운영 호스트에 **SSH로
  접속한 뒤** 수행한다. 로컬 WSL은 dev 환경이다. 접속 정보는 `docs/prod-access.local.md` 참고.
- 이미지 전송, 컨테이너 교체, 설치를 시작하기 직전에 서버에서 `scripts/check-host-package-window`를 돌린다. 운영체제의
  자동 패키지 업데이트가 돌고 있거나 30분 안에 시작하면 1로 끝난다. 이때는 업데이트가 끝난 뒤에 시작한다. 업데이트가
  containerd나 docker를 다시 시작하면 배포가 도중에 끊기기 때문이다. 2는 판정하지 못했다는 뜻이며 배포하지 않는다. 이
  점검은 읽기만 하고, Manager 설치 프로그램은 스스로 먼저 돌린다.
- dev 기본 네트워크는 host 모드(`KTDM_DOCKER_NETWORK_MODE=host`)이며 운영도 동일하게 둘 수 있다.

## 2. 소스·설정 전달

### 공용 다중 아키텍처 빌더(T-510)

개발 PC의 Ubuntu-26.04 WSL2에서만 실행한다. 소스·의존성·출력과 Docker data-root,
BuildKit 캐시 볼륨의 실제 경로가 모두 ext4여야 한다. 원격 context·Docker Desktop
전달 소켓·별도 원격 buildx node는 쓰지 않는다. 아래 확인 결과가 다르면 중단한다.

```bash
findmnt -n -o FSTYPE -T "$PWD"
docker context inspect --format '{{.Endpoints.docker.Host}}'
docker info --format '{{.Name}} {{.DockerRootDir}}'
findmnt -n -o FSTYPE -T "$(docker info --format '{{.DockerRootDir}}')"
docker buildx inspect kt-multiarch
```

로컬 dockerd와 unix 소켓, DOCKER_HOST·DOCKER_CONTEXT 재지정 여부를 확인한다.
빌더가 없을 때만 아래처럼 만든다. 기존 공용 빌더를 지우거나 기본값을 바꾸지 않는다.
GC는 40GB를 목표로 설정한다. 공간 부족 시 다른 작업의 캐시를 지우지 말고 중단한다.

```bash
mkdir -p "$HOME/dev/wsl-builds"
printf '%s\n' '[worker.oci]' '  gc = true' '  maxUsedSpace = "40GB"' > "$HOME/dev/wsl-builds/kt-multiarch.toml"
docker buildx create --name kt-multiarch --driver docker-container --buildkitd-config "$HOME/dev/wsl-builds/kt-multiarch.toml" unix:///var/run/docker.sock
```

WSL 재시작 뒤 arm64 binfmt 등록이 없을 때만 승인 후
`docker run --privileged --rm tonistiigi/binfmt:qemu-v9.2.2 --install arm64`를 실행한다.
`docker buildx inspect kt-multiarch --bootstrap`에서 두 플랫폼과 단일 로컬 노드를,
`docker volume inspect buildx_buildkit_kt-multiarch0_state --format '{{.Mountpoint}}'`로
얻은 경로의 파일시스템을 위 findmnt로 확인한다. 빌드·운반은 이 문서의 ADR-67 순서를 따른다.
같은 빌더에서 두 플랫폼의 전후 크기와 최초·반복 빌드 시간을 기록한다.



Manager 릴리스는 n150과 odroid에 동일한 병합 리비전을 같은 배포 작업으로 설치한다. 각 호스트의 배포 전 점검을 통과한 뒤
해당 아키텍처의 오프라인 의존성을 사용한다. 두 호스트에서 설치 리비전과 Manager `/health` 200, 대상 설정 검증을 확인해야
배포 작업을 닫는다. n150에서는 `pin verify`를 실행하고 Manager 리비전이 어긋나면 실행 바인딩을 재결박한다.

운영 호스트에는 추적된 런타임 소스만 전달한다. `.env`, `frontend/.env.production`,
`frontend/.env.local`, `docker-compose.override.yml`, `*.local.md`와 같은 운영·민감 파일은
rsync 대상에 포함하지 않는다. 비밀 설정은 운영 호스트에서 별도로 안전하게 준비한다. 둘 중 하나:

- **rsync**(소스 디렉터리만 복사, GitHub 인증 불필요):
  ```bash
  rsync -az backend/src/ \
    <user>@<prod-host>:~/kor-travel-docker-manager/backend/src/
  ```
  frontend는 소스를 옮겨 운영 박스에서 빌드하지 않는다 — WSL에서 빌드한 디렉터리를 옮긴다(§4, ADR-67).
- **git clone** 후 운영 호스트의 추적 파일을 갱신하고 `.env` / `frontend/.env.production`을
  별도로 안전하게 준비한다. `--delete`와 저장소 루트 전체 동기화는 사용하지 않는다. 신규
  설치는 아래 trusted installer를 우선하고, 이 rsync 절차는 기존 rsync 배포본을 갱신할 때만 쓴다.

**두 번째 호스트 odroid(ADR-58 accepted — 설치 완료, 2026-10-17 NH-6 #524).** odroid(`192.168.1.13`, aarch64)에도 같은 절차로 root clone + trusted
installer를 쓴다. 다른 점은 셋이다: (1) wheelhouse는 n150 사본을 옮기지 않고 **odroid 현지에서 root 소유로 발행**한다(amd64 wheel은
쓸 수 없다, §3.1); (2) 이미지는 arm64이고 레지스트리를 두지 않는다(같은 tag가 호스트마다
다른 arch 내용을 갖는다). 처음에는 odroid 현지 빌드였으나 **2026-11-24 소유자 결정으로 운영 박스 빌드는 금지**다 — Windows
개발 장비 WSL에서 arm64로 교차 빌드해 tar로 옮긴다(dagster-host는 ADR-67 `scripts/dagster_host_image.py`, compose `build:`가 있는
그 밖의 이미지 운반 경로는 ADR-67 후속); (3) 설치 **전제**로 `docker compose` v2 플러그인과 buildx가 있어야 한다 —
2026-10-13 실측 odroid에는 둘 다 없다(python docker-compose 1.29.2만; Manager는 `docker compose` subprocess를 전제한다). 전체 초기화
순서와 플립 절차는 §9.

### 두 호스트 전환 순서(T-510·백업 v2)

1. Common 릴리스 뒤 백업 사본 전용 매니페스트와 프런트 제작본을 다시 고정하고 CI·리뷰를 마친다.
   승인된 같은 병합 SHA로 §3의 backend wheel·§4의 필요한 프런트·§8.2의 두 arch 이미지를 WSL에서 만든다.
   두 호스트 각각 이전 revision·wheelhouse·이미지·프런트와 실제 Compose 프로젝트·파일·overlay 경로를 기록한다.
   운영 중인 컨테이너의 `com.docker.compose.project`와 `com.docker.compose.project.config_files`를 확인한다.
2. 호스트별 점검 창에서 §8.2의 해당 arch tar를 load하고 §3의 신뢰 설치(미리 만든 wheel 옵션 포함)와
   설치 뒤 대조를 수행한다. n150은 pinned 실행 결박·검증과 §4의 대시보드 교체를 포함한다.
   odroid는 자체 arm64 wheelhouse와 기존 서비스 범위를 유지한다. 두 곳 다 `ktdctl targets validate --json`과
   backend 상태를 확인한다. 한 호스트가 실패하면 다음 호스트 전환을 중단한다.
3. Manager 소유 plane만 §8.2의 사전 점검·dry-run 후 승인된 차이를 반영한다. odroid가 여전히
   `kor-travel-odroid` 소유라면 Manager에서 confirm하지 않는다. 해당 프로젝트의 실제 compose와 overlay에
   새 이미지·Geo 전용 마운트를 먼저 반영하고 그 프로젝트로만 교체한다. 파일이나 서비스 소유가 불명확하면 중단한다.
4. plane 명령은 gateway를 바꾸지 않는다. Manager 소유 호스트의 설치 루트에서 **소유한 서비스만**
   `docker compose pull kor-travel-dagster-gateway kor-travel-prometheus-query-gateway`로 받은 뒤
   `docker compose up -d --no-deps --no-build kor-travel-dagster-gateway kor-travel-prometheus-query-gateway`로
   교체한다. 상태·이미지 digest·인증 경계·질의 경로를 대조한다. 실패 시 보존한 이미지와 §3·§4의 이전 릴리스를
   사용해 되돌린다. 볼륨이나 DB를 지우지 않는다.
5. 백업 엔진은 v2만 읽는다. 옛 세 파일과 예약 작업은 그대로 둔다. v1 엔진 산출물은 자동 이관하지 않는다.
   등록은 독립 사본을 만들므로 공간과 출처를 먼저 확인한다. `KTDM_RESTORE_WRITERS_<ROLE>` 미설정 시 교체가 막힌다.
   빈 값은 쓰는 컨테이너가 전혀 없다는 명시적 선언이다. 배포 점검은 인증된 이력 조회까지만 한다.
   실제 생성·교체·정리·리허설을 배포 점검으로 실행하지 않는다.

### 복원 교체·되돌림 중 쓰기 컨테이너 정지 장애

교체와 되돌림은 실행 중인 컨테이너만 정지 직전에 실행 기록의 `writer_intent`에 누적한다.
기록에 실패하면 해당 정지를 시도하지 않는다. 정지 응답을 잃으면 재조회 때 실행 중이어도
뒤늦게 멈출 수 있어 자동 기동하지 않고 `failed_latched`로 남긴다. 이미 정지한 서비스는
대상에서 제외한다. 점검 중에는 다른 작업자가 컨테이너를 정지·교체하지 않도록 조율한다.

1. `ktdctl db-restore runs <role> --json`에서 해당 실행의 `writer_intent`와
   `failed_writers`를 함께 본다. 강제 종료 뒤에는 실행자가 사라진 `running` 기록에 전자만
   남을 수 있다. 되돌림은 원래 교체와 다른 실행 ID를 쓴다.
2. Docker의 정지 처리가 끝났는지, 서비스 DB와 쓰기 대상이 맞는지 확인한다. 두 목록에 있는
   컨테이너의 호스트 소유권과 역할 설정을 대조하고 필요한 서비스만 운영자가 재개한다.
   이전 버전의 기록에 정지 의도가 없다면 장애 전 가동 상태를 별도로 확인한다.
3. `ktdctl db-restore resolve <role> <run_id> --confirm "RESOLVE <run_id>"`로 확인한다.
   설정에서 빠졌거나 실행 중임을 확인할 수 없는 대상이 있으면 잠금을 유지한다.
   이 명령은 기록을 보고 컨테이너를 기동하지 않는다.

### UI 비밀번호 교체

켜기, 배포 전 관문, 백업, 되돌리기는 [ui-password.md](ui-password.md)가 정본이다. 배포할 때 알아 둘 것은 셋이다.

- **배포해도 되는지는 관문이 정한다.** Manager의 배포 명령은 스스로 부르고, 밖의 compose는 `ktdctl ui-password gate <앱>`으로 본다. `status`는 지금 도는
  컨테이너의 상태다. 1이나 2로 끝나면 표시된 조치를 따른다. 조치가 재생성이면 관문을 통과한 배포로 고친다.
- 켠 앱은 저장소, 볼륨, 경로가 없거나 이미지가 기능을 지원하지 않으면 **컨테이너를 멈추기 전에** 배포가 거부된다.
- 이 기능이 있는 Manager를 두 호스트에 먼저 설치하고, 그 다음 Transport의 새 compose를 배포한다. 거꾸로 하면 다음 관리 웹 후보 배포가 막힌다.

### 남은 Map Valkey 컨테이너

n150의 `kor-travel-map-valkey`는 Map의 주소 조회 캐시로 다시 쓴다(소유자 결정 2026-12-22). Map 코드가 준비될 때까지 컨테이너를 그대로 둔다.
멈추거나 지우지 않는다([docker-management.md](docker-management.md) §7.3b).

### 2.1 runtime pin registry는 배포 트리 밖에 둔다 (설치 전 필수 준비)

Map·PinVi pinned revision은 소스코드 상수가 아니라 root 소유 JSON registry 파일에
있다(`docs/docker-management.md` 5.1의 `ktdctl pin` 절). trusted installer는 설치할 때마다
새 release 디렉터리를 만들고 `/opt/kor-travel-docker-manager` symlink를 그쪽으로 넘기므로,
registry가 트리 안에 있으면 다음 release 설치가 회전 결과를 덮어쓴다.

설치 root(`/opt/kor-travel-docker-manager`)에서 실행하면 env가 없어도 기본값이 자동으로
트리 밖을 가리키므로 별도 설정이 필요 없다. 다른 경로를 쓰려면 두 env로 덮어쓰되,
백엔드와 CLI 양쪽 환경에 동일하게 넣어야 한다(값이 다르면 조회 API가 stale을 본다).

```bash
# 설치 root에서 도는 경우의 기본값(별도 설정 불필요)
/var/lib/kor-travel-docker-manager/runtime-pins.json          # registry, root 0600
/var/lib/kor-travel-docker-manager-public/runtime-pins.json   # 공개 사본, 0644

# 다른 경로를 쓰려면
KTDM_RUNTIME_PINS_FILE=<배포 트리 밖 경로>
KTDM_RUNTIME_PINS_PUBLIC_FILE=<배포 트리 밖, 비-root가 읽을 수 있는 경로>
```

**회전 요청 디렉터리**(대시보드가 요청을 남기는 자리)는 installer가 **최초 1회만**
`/var/lib/kor-travel-docker-manager-requests`를 `root:root 0700`으로 만든다. backend를
비-root로 돌리는 호스트에서는 설치 후 소유자를 그 사용자로 바꾼다:

```bash
sudo chown <backend-user>:<backend-group> /var/lib/kor-travel-docker-manager-requests
```

이 chown은 **한 번만** 하면 된다. 이후 설치는 이미 있는 디렉터리의 소유권을 보존하고
안전성(symlink 아님, group/other 쓰기 금지)만 검증한다 — 예전에는 `install -d`가 매
설치마다 소유자를 root로 되돌려, 비-root backend 호스트에서 업그레이드 때마다 회전 요청
경로가 침묵 회귀했다(GM-04).

**group-writable로 만들지 않는다**(`0770` 등). 무결성 검사가 그 디렉터리를 영구히
거부해 회전 요청 경로 전체가 잠긴다 — installer도 group/other 쓰기가 열린 기존
디렉터리를 발견하면 설치를 중단한다.

**공개 사본은 별도 트리에 둔다.** installer가 `/var/lib/kor-travel-docker-manager`를 매
설치마다 `0700 root:root`로 되돌리므로, 그 안에 사본을 두면 비-root 백엔드가 traverse조차
하지 못해 조회 API가 영구히 `unknown`이 된다(n150 실측). 사본에는 공개 저장소 커밋 SHA와
회전 메타뿐이라 비밀이 없다.

배포 트리 안(`/opt/kor-travel-docker-manager/...`) 경로로는 회전이 **거부된다** — 다음
release 설치가 회전 결과를 조용히 되돌리기 때문이다.

- registry 본체는 root `0600`이어야 한다(그룹·타인 접근 가능하면 회전이 거부된다).
  공개 사본은 비-root backend가 읽어야 하므로 `0644`이며 secret을 담지 않는다.
- 최초 1회만 저장소의 개발 기본값을 seed로 부트스트랩한다. 이후 M05 pair 회전은
  `pin rotate-pair`다.
  ```bash
  cd /opt/kor-travel-docker-manager
  sudo -n backend/.venv/bin/ktdctl pin init --confirm   # 기본 seed: config/runtime-pins.seed.json
  sudo -n backend/.venv/bin/ktdctl pin show
  sudo -n backend/.venv/bin/ktdctl pin verify
  ```
- **`pin verify`는 현재 pinset이 재시도 금지 상태이면 비정상 종료한다.** digest가 맞아도
  그 상태에서는 `rebuild-pinned`가 거부되므로, verify가 0을 반환할 때만 재구축을 시작한다.
- **백업·보존 대상**: 위 두 파일과 같은 디렉터리의 `runtime-pins.<digest>.json`
  보존본(= 회전 이력이자 `pin rollback`의 유일한 소스). git 밖에 있으므로 이 디렉터리가
  유실되면 롤백 소스도 함께 유실된다. `KTDM_OFFBOX_HOST` 등을 설정했다면
  `ktdctl offbox-sync run`이 이 디렉터리를 6개 role 백업과 함께 원격으로 옮기고
  재검증한다(`docs/docker-management.md` "offbox-sync" 참고) — 로컬 디스크 유실이
  이 소스까지 함께 삼키는 시나리오를 없앤다.
- registry가 없으면 `rebuild-pinned`와 pin 조회는 fail-close하고, 조회 API는 값을
  추측하지 않고 `unknown`을 표시한다. 그 외 target 관리·컨테이너 제어·백업 조회 등
  나머지 기능은 영향받지 않는다(검증 완료).
- registry 파일은 root 소유 `0600`, 공개 사본은 `0644`여야 하며 group/other 쓰기 권한이
  있으면 읽기 자체가 거부된다. `config/runtime-pins.seed.json`은 추적되는 **읽기 전용
  seed**이며 회전 대상이 아니다.
- **seed도 root 소유여야 한다.** root가 사용자 소유 파일을 신뢰 입력으로 읽지 않기
  때문이다. trusted installer는 트리 전체를 `root:root`로 설치하므로 정상 경로에서는
  자동으로 만족한다. 수동으로 seed를 옮겨 왔다면 `install -o root -g root -m 0644`로
  배치한다(사용자 소유 seed는 `pin init`이 거부한다 — n150 실측).

#### Map 단일 LOGIN 자격증명은 **운영자가** `.env`에 넣는다 (ADR-100)

ADR-100이 Map의 LOGIN role 셋(`ktm_feature_migrator` / `ktm_feature_api_runtime` /
`ktm_feature_dagster_runtime`)을 `ktm_feature_service` 하나로 합쳤다. 새 compose는 그
하나의 자격증명 쌍을 **모든** Map service에 먹인다 — db-role-bootstrap,
application-schema one-shot, api, dagster, dagster-daemon. 옛 세 이름의 superset 창은
ADR-53(D10)으로 닫았다 — `KOR_TRAVEL_MAP_{MIGRATOR,API_RUNTIME,DAGSTER_RUNTIME}_{PG_DSN,PASSWORD}`는
어느 service도 받지 않는다. DSN 포트는 공용 instance의 `-p`(`KOR_TRAVEL_SHARED_DB_PORT`, 기본 11000)이고
C6c가 "정확히 하나의 PostgreSQL 서버의 `-p`"로 확인한다(ADR-53). Map fresh bootstrap은 그 instance의
admin으로 돈다 — Map 전용 superuser·bootstrap DSN 키(`KOR_TRAVEL_MAP_POSTGRES_{USER,PASSWORD}`·
`KOR_TRAVEL_MAP_BOOTSTRAP_PG_DSN`)는 없다.

```
KOR_TRAVEL_MAP_SERVICE_PASSWORD=<48자 영숫자>
KOR_TRAVEL_MAP_PG_DSN=postgresql+asyncpg://ktm_feature_service:<같은 값>@127.0.0.1:<KOR_TRAVEL_SHARED_DB_PORT>/kor_travel_map
```

**Manager는 이 값을 만들지 않는다.** M05를 폐기하면서 `.env`에 role 자격증명을 심고 그
해시로 재개를 게이팅하던 경로가 함께 사라졌다(`compose_service.py`의
`prewrite_admission` 주석). 그 전까지는 Manager가 넣었으므로 운영자가 신경 쓸 일이
아니었고, 사라진 뒤에도 이 문서가 그것을 이어받지 못했다.

두 값이 없으면 재구축은 **stage `prebuild_snapshot`** 에서 죽는다. compose가
`${KOR_TRAVEL_MAP_PG_DSN:?...}`를 쓰므로 resolved 문서를 만드는 단계에서 막힌다.
2026-09-23에는 봉인된 실패가 stage 한 단어만 남겨 원인이 보이지 않았다. ADR-51 G-2부터는
output leaf의 `stderr.log`에 compose의 `required variable ... is missing a value` 문구가
그대로 남는다. 그 문구가 보이거나 확인이 필요하면 `.env`에 키가 있는지 본다:

```bash
for k in KOR_TRAVEL_MAP_SERVICE_PASSWORD KOR_TRAVEL_MAP_PG_DSN; do
  sudo grep -q "^$k=" /opt/kor-travel-docker-manager/.env && echo "$k: 설정됨" || echo "$k: 없음"
done
```

특수문자 없는 영숫자를 쓴다 — DSN에 그대로 들어가므로 URL 인코딩이 필요해지면 두 값이
갈릴 수 있다. 값을 바꿀 때는 `.env`를 먼저 백업하고(`cp -a`) 바꾼다. (예전 이 자리의 "`journal`이
없는 시점에만" 경고는 v8 journal 시절의 것이다 — ADR-51 B3에서 journal이 사라져 더는 해당하지
않는다. 배포는 매번 멱등이다.)

퇴역한 키 셋(`KOR_TRAVEL_MAP_APPLICATION_FRESH_MIGRATE_FENCE_DIR`,
`..._FRESH_FINALIZE_FENCE_DIR`, `KOR_TRAVEL_MAP_APPLICATION_FINAL_PERMIT_DIR`)은
ADR-101에서 소비자가 사라졌다. `KOR_TRAVEL_MAP_DAGSTER_STORAGE_PERMIT_DIR`와
`KOR_TRAVEL_MAP_DAGSTER_STORAGE_CONFIG_SHA256`은 ADR-51 D-3에서 compose가 더 참조하지
않는다(Map M1 이후 storage one-shot이 읽지 않는다). 모두 남아 있어도 무해하므로 굳이 지우지
않는다.

#### 재시도 금지(terminal) pinset과 재구축 선행 절차

`rebuild-pinned`는 registry가 terminal로 등재한 pinset에 대해 **어떤 mutation보다 먼저**
거부한다. 2026-08-28 기준 동봉 seed는 현재 pinset을 terminal로 등재하고 있다(근거: PinVi
`docs/journal.md` 2026-08-27 — 해당 candidate는 역사 증거로 보존하며 재시도하지 않는다).
따라서 새 재구축은 **회전이 선행되어야 한다.**

```bash
cd /opt/kor-travel-docker-manager
sudo -n backend/.venv/bin/ktdctl pin show          # 현재 상태와 차단 여부 확인
sudo -n backend/.venv/bin/ktdctl pin rotate-pair \
  --map-revision <Map 40-hex 커밋> --pinvi-revision <PinVi 40-hex 커밋> \
  --reason "<직전 candidate의 terminal 사유와 그것을 고친 revision>" \
  --block-previous --confirm
sudo -n backend/.venv/bin/ktdctl pin verify        # 0이면 재구축 가능
sudo -n backend/.venv/bin/ktdctl pinvi-pair rebuild-pinned --confirm
```

M05 source pair는 role별 `pin rotate` 두 번으로 바꾸지 않는다. 첫 write가 intermediate pinset을
만들면 source pair 검증 실패가 one-shot ledger를 소비할 수 있으므로 `pin rotate-pair`만 사용한다.

M05는 PinVi의 `scripts/m05_activation_attestation.py`가 관리 웹의 `/api/auth/login`으로 로그인하는 버전에서만 돌린다.
이 파일이 옛 방식(API의 `/auth/login`)이면 이전 PinVi이고, M05는 실행권을 쓰기 전에 거절한다.
이전 PinVi를 둔 채 Map만 급히 배포할 때는 M05를 건너뛴다.
재구축은 M05 결과를 보지 않으며, Map과 이전 PinVi의 연결은 재구축이 끝날 때 직접 확인한다. M05가 꼭 필요하면
격리 환경에 이전 Manager 릴리스를 통째로 설치해 돌린다(운영 설치의 파일을 바꾸지 않는다). 건너뛴 시험은 PinVi를
배포할 때 새 pair로 한 번 돌린다.

재구축은 Map이나 PinVi의 DB를 백업하는 동안에는 시작하지 않는다. 멈춘 뒤에 백업이 시작되면 그 DB의 migration 앞에서 최대 10분
기다린다. 그래도 끝나지 않으면 Map과 PinVi가 멈춘 채로 실패한다. 백업이 끝나기를 기다리거나 백업을 멈춘 뒤 같은 재구축을 다시 돌린다.

`--reason`은 world-readable 공개 사본과 조회 API에 그대로 기록되므로 비밀을 적지 않는다.
`--block-previous`는 직전 pinset을 terminal로 등재해 재시도를 영구 차단한다 — 회전 사유가
"직전 candidate가 실패로 끝났다"인 경우의 표준 사용법이다. 의도적으로 `pin unblock`은
제공하지 않는다.

v5 terminal은 source materialization의 감사 기록이다. v6 execution registry를 도입한 뒤에는
`ktdctl pin migrate-execution-v6 --confirm`과 `ktdctl pin verify`가 현재 trusted Manager
implementation의 실행 가능 여부를 정한다. v5 기록에는 Manager revision이 없으므로 과거 v6
execution으로 이관하거나 추측하지 않으며, 새 v6 execution이 실제로 terminal이 된 경우에만 그
execution을 다시 거부한다.

## 3. 신뢰된 운영 설치와 백엔드 (FastAPI, uvicorn :12901)

운영 설치는 외부 `get-pip.py`와 비고정 `pip install -e .`를 쓰지 않는다. 운영 호스트에 설치할
**머지된 commit**을 가진 **root 소유** source clone과 root 소유 오프라인 wheelhouse(§3.1)를 두고, 그
clone의 `scripts/install-ktdm-trusted-release`를 root로 실행한다(ADR-51 D). clone이 root 소유여야 하는
이유: root가 실행하는 installer와 release가 되는 archive가 다른 계정의 쓰기 아래에 있으면, 그 계정
(예: 공개 트래픽을 받는 `ktdm-frontend`의 실행 계정)이 다음 설치를 가져간다. installer는 root 소유가
아닌 clone을 거부한다.

설치 root `/opt/kor-travel-docker-manager`는 현재 release를 가리키는 **상대 symlink**이고, release는
`/opt/ktdm-release-<sha40>/`(root 0755)다. 경로 문자열이 그대로라 launcher·systemd·Map 호스트
스크립트는 바뀌지 않는다. compose 프로젝트 루트는 이 symlink 경로 그대로 쓴다 — release 경로로
풀리면 상대 bind가 지워질 release에 묶인다.

installer가 하는 일은 이것뿐이다(순서대로).

1. host 변경 lock G를 잡는다(§3.z). 다른 mutation이 돌고 있으면 기다리지 않고 종료 코드 2로 끝난다.
   G는 설치 내내(빌드 포함 1~2분) 쥔다 — 그동안 재구축·M05·UI mutation은 거절되고, 반대로 그것들이
   돌고 있으면 설치가 거절된다.
2. clone에 그 commit이 있는지 본다(없으면 `git fetch` 먼저). 작업 트리는 보지 않는다 — release는
   `git archive <sha>`로 만든다.
3. `/opt/ktdm-release-<sha>`에 revision 표식이 없으면 처음부터 만든다. archive를 풀고 group/other
   쓰기를 지운다(실행 비트는 git index 그대로). wheelhouse로 venv를 만들고 `ktdctl` wrapper를 쓰고
   import를 확인한 뒤 **마지막에** `.ktdm-source-revision`을 쓴다. 표식이 있으면 그대로 다시 쓴다
   (같은 sha 재설치·롤백).
4. git에서 `docker-compose.yml`을 읽어 release에 읽기 전용 사본 `.ktdm-release-compose.yml`(0444)을 쓴다 —
   C6c 보호 참조의 원본이다(ADR-51 결정 5). 표식 유무와 관계없이 매번 쓰므로 같은 sha 재설치가 빠진 사본을
   복구한다. UI가 고친 `docker-compose.yml`은 새 release에 넘어가지 않는다 — 설치마다 git 원본으로 돌아간다.
   그다음 지금의 `.env`를 새 release로 복사한다(root 0600). 모든 `.env` 쓰기는 G 아래에 있다.
5. release의 tmpfiles 유닛(§3.z), backend 유닛, frontend 유닛(`.env`의 `KTDM_FRONTEND_*`, §4),
   백업 logrotate(`KTDM_BACKUP_ROOT`, §3.x)를 설치하고 enable한다. 키가 없으면 그 항목을 건너뛰고
   stderr에 한 줄 남긴다(frontend 키가 없으면 이미 있던 frontend 유닛은 disable·삭제한다). 값이 틀리면
   (root 계정, 안전하지 않은 경로, root 소유가 아닌 npm, 없는 디렉터리·그룹) 설치를 멈춘다. 여기까지
   어디서 실패해도 설치 root와 도는 backend는 그대로다 — 단 `/etc`의 유닛·tmpfiles·logrotate는 이미 새
   release의 것일 수 있다.
6. `ktdm-backend`를 멈추고 symlink를 넘기고 다시 띄운 뒤, **그 유닛의 프로세스**가 `/health` 200을
   내는지 60초 기다린다. 멈춘 뒤 넘기는 이유는 실행 중인 backend가 새 release의 모듈을 섞어 읽지 않게
   하려는 것이다. 프론트엔드는 재기동하지 않는다(§4).
7. 건강하면 새 release와 직전 release만 남기고 나머지 `/opt/ktdm-release-<sha40>` 폴더를 지운다. symlink와 이름이 다른 폴더는
   건드리지 않는다. 단 컨테이너(멈춘 것 포함)의 마운트
   원본이나 compose 라벨(`config_files`·`working_dir`·`environment_file`)이 가리키는 release와, 도는 컨테이너가 시작할 때 폴더째 붙여
   아직 붙잡고 있는 release(`/proc/<pid>/mountinfo`)는 지우지 않고 stderr에
   `kept old release <이름>: still used by <컨테이너>`를 낸다. 그 컨테이너를 설치 root 경로로 다시 만들면 다음 설치가 지운다.
   Docker에서 두 번 확인하지 못하면 아무것도 지우지 않는다. 지우다 실패하면 stderr에 `could not remove old release <이름>`을 내고 다음
   설치가 다시 지운다. 어느 쪽이든 설치는 성공이다. 이미 설치된 sha를 다시 설치하면 정리를 건너뛴다.
   파일 하나만 붙인 컨테이너는 세지 않는다. 지워도 도는 동안 내용이 남고, 다음 시작은 새 release의 파일을 붙인다.
   설치 root 경로로 붙인 컨테이너도 다시 만들기 전에는 시작할 때의 release를 본다. 설정이나 규칙을 바꾼 release를 설치했으면
   reload가 아니라 다시 만든다. 중앙 Prometheus는 [경보 규칙](weather-alerting.md) §5의 2단계로 한다.

```bash
SHA=<exact-40-hex-merged-commit>
CLONE=/var/lib/kor-travel-docker-manager/src          # root 소유 clone (상위가 root 0700)
sudo test -d "$CLONE/.git" || sudo git clone -q --no-checkout \
  https://github.com/digitie/kor-travel-docker-manager.git "$CLONE"
sudo git -C "$CLONE" fetch -q origin && sudo git -C "$CLONE" checkout -q -f "$SHA"
WHEELHOUSE=<this-release's-root-owned-offline-wheelhouse>   # 예: /var/lib/kor-travel-docker-manager/manager627-offline-<sha12>-<host>/wheelhouse
sudo "$CLONE/scripts/install-ktdm-trusted-release" --expected-source-revision "$SHA" --wheelhouse "$WHEELHOUSE" "$CLONE"
```

배포 호스트에서 backend 빌드가 금지된 경우에도 같은 설치기를 사용한다. 깨끗한 WSL ext4에서 Python 3.14로
동일한 병합 revision을 archive로 풀어, 저장소 루트 기준 `python -m pip wheel --no-deps ./backend`로
`kor_travel_docker_manager_backend-…-py3-none-any.whl`을 만든다. SHA-256을 확인하고 운영 호스트의
root 소유·group/other 쓰기 금지 경로로 전달한 뒤 위 명령에
`--backend-wheel <절대 경로> --expected-backend-wheel-sha256 <SHA-256>`을 추가한다.
설치기는 digest와 archive 대비 설치한 backend 소스를 확인하고, wheelhouse의 바이너리만 설치한다.

**이 블록이 유일한 정본 설치 경로다**(두 호스트 같음). 홈 디렉터리 래퍼(n150 `~/install-mgr.sh` 등)는 정본이 아니고 문서도 그것을
가리키지 않는다 — 래퍼는 wheelhouse 경로를 기본값으로 박아 두기 쉬워, release마다 바뀌는 wheelhouse를 놓친다(2026-12-12 n150 사본의
기본값 `wheelhouse-9cb7e972b9db`에는 constraints의 `pip==26.3`이 없었다). 한 설치는 **위 블록 + 아래 "설치 뒤 확인과 실행 레지스트리
반영" 블록(rebind·verify)이 한 묶음**이다 — `SHA`·`WHEELHOUSE` 두 값만 바꿔 둘을 그대로 붙인다. `WHEELHOUSE`는 그 release용으로 발행한
root 소유 디렉터리이고, constraints가 고정한 pip wheel이 있는지로 고른다:
`pin=$(sed -n 's/^pip==//p' "$CLONE/backend/constraints.txt"); ls "$WHEELHOUSE"/pip-"$pin"-*.whl`(없으면 그 wheelhouse가 아니다 —
installer도 같은 이유로 멈춘다, §3.1).

**설치하기 전에 두 서버에서 공개된 예시 비밀값이 남아 있는지 본다.** 새 release는 예시 값을 거부하므로, 남아 있으면 설치 뒤의 배포가 멈춘다.
Manager 자신의 수집 토큰은 두 서버 모두에서, 나머지 수집 토큰은 Prometheus가 있는 서버에서 비어 있지 않은지도 본다. 아래 명령은 읽기만 하고 값은 출력하지 않는다.

```bash
sudo awk -F= '{ v = $0; sub(/^[^=]*=/, "", v); gsub(/["\047 \t\r]/, "", v) }
  /^KOR_TRAVEL_MAP_(ADMIN_PROXY_SECRET|API_SERVICE_TOKEN|API_CURSOR_SIGNING_SECRET)=/ {
    print $1, "예시 값:", (v ~ /change-me/ ? "true" : "false") }
  /^(KOR_TRAVEL_MAP_API|KOR_TRAVEL_WEATHER|KOR_TRAVEL_GEO|TRANSPORT|FOREST|PINVI|KTDM)_METRICS_TOKEN=/ {
    print $1, "값 있음:", (v != "" ? "true" : "false") }' /opt/kor-travel-docker-manager/.env
docker ps --format '{{.Names}}' | grep -i prometheus    # 나오면 Prometheus가 있는 서버다
```

- "예시 값"이 하나라도 `true`면 설치를 멈추고 알린다. 이 값은 Map과 PinVi가 함께 쓰므로 바꾸는 순서를 먼저 정한다.
- `KTDM_METRICS_TOKEN`은 모든 서버에 같은 값으로 있어야 한다(공백 없는 ASCII 32자 이상). 없거나 짧으면 어느 서버에서든 installer가 멈춘다. 설치 순서는 Prometheus가 있는 서버가 먼저다. 그 서버에서는 아래 명령을 **한 묶음으로** 이어서 돌린다. 첫 줄은 새 compose가 요구하는 값이 root `.env`에 모두 있는지 본다. 없으면 이름을 알리고 설치하기 전에 멈춘다. 새 Manager는 토큰이 없는 수집을 받지 않으므로, 사이가 벌어지면 자기 수집이 실패로 잡히고 경보가 울린다. 두 서버의 `up{job="kor-travel-docker-manager"}`가 1인지 본 뒤 다른 서버에 설치한다.

  ```bash
  R=/opt/kor-travel-docker-manager &&
    sudo docker compose --project-directory "$R" --env-file "$R/.env" -f "$CLONE/docker-compose.yml" \
      config --quiet prometheus &&
    sudo "$CLONE/scripts/install-ktdm-trusted-release" --expected-source-revision "$SHA" --wheelhouse "$WHEELHOUSE" "$CLONE" &&
    sudo docker compose --project-directory "$R" --env-file "$R/.env" -f "$R/docker-compose.yml" \
      up -d --no-deps --no-build --pull never --force-recreate prometheus
  ```

- Prometheus가 있는 서버에서 "값 있음"이 `false`이거나 아래 여섯 토큰 가운데 나오지 않은 이름이 있으면 installer가 그 이름을 알리고 바꾸기 전에 멈춘다. 설치하기 전에 앱과 같은 값을 넣는다: `KOR_TRAVEL_MAP_API_METRICS_TOKEN`, `KOR_TRAVEL_WEATHER_METRICS_TOKEN`, `KOR_TRAVEL_GEO_METRICS_TOKEN`, `TRANSPORT_METRICS_TOKEN`, `FOREST_METRICS_TOKEN`, `PINVI_METRICS_TOKEN`. geo API가 읽는 이름은 `KTG_METRICS_TOKEN`이고 나머지는 앱에서도 같은 이름이다. Prometheus가 없는 서버에서는 이 여섯이 비어 있어도 된다.
- PinVi는 `prometheus`가 토큰을 보내기 시작한 뒤 `pinvi-api`를 compose로 한 번 다시 만들어 `PINVI_METRICS_TOKEN`을 받게 하고, 그다음 토큰을 요구하는 버전을 배포한다. `apply-core-candidate pinvi`는 도는 컨테이너의 환경을 옮기므로 이 순서를 바꾸면 새 버전이 토큰을 받지 못한다. `run-pinned-rebuild-once`로 새 버전을 올리면 root `.env`로 렌더한 compose에서 토큰을 받으므로 미리 다시 만들지 않는다.
- geo도 같다. geo API는 Manager compose가 아니라 odroid의 호스트 compose로 떠서 Manager root `.env`를 읽지 않는다. 순서는 [service-current-release.md](service-current-release.md)의 "새 환경 변수를 넣을 때"를 따른다.
- 같은 이름이 두 번 나오면 마지막 줄의 값이 쓰인다.
- 줄 끝에 주석이 있으면 답이 틀릴 수 있고, `export`를 붙였거나 들여 쓴 줄은 나오지 않는다. 그런 줄이 있으면 서버에서 파일을 직접 열어 확인한다. 값은 옮겨 적지 않는다.

실행되는 installer는 clone 작업 트리의 것이다 — 설치할 commit을 checkout한 뒤 그 installer를
돌린다. installer는 `cd /`로 시작하므로 어디서 실행해도 현재 디렉터리의 파일을 읽지 않는다. **`--wheelhouse`는 필수다**(또는 env
`KTDM_TRUSTED_RELEASE_WHEELHOUSE`) — 기본값은 없다. 옛 기본 `/var/lib/kor-travel-docker-manager/wheelhouse`는 n150에서
2026-07-31에 멈춘 사본이라 `backend/constraints.txt`가 고정한 `pip==26.3` wheel이 없고(Manager bc569771 설치가 그 기본값으로
돌다 venv bootstrap에서 멈췄다), odroid에는 그 경로가 아예 없다. 지금 운영의 wheelhouse는 release마다 발행한 root 소유
디렉터리다(예: `manager627-offline-db78d1a869c6-<host>/wheelhouse` — pip 26.3 포함). installer는 새 release를 만들기 전에
그 commit의 constraints가 고정한 pip wheel(`pip-<pin>-*.whl`)이 wheelhouse에 있는지 보고, 없으면 아무것도 지우지 않고 멈춘다.
그보다 먼저 서버의 `python3`가 그 commit이 고정한 버전(`backend/pyproject.toml`의 `python = "~3.14"`)과 같은 minor인지 보고, 다르면
아무것도 바꾸지 않고 멈춘다. 시험하지 않은 Python으로 운영이 바뀌는 것을 막는다. 이미 완성된 release를 다시 설치하거나 되돌릴 때도 본다.
고정 전의 옛 commit은 `python = "^3.11"`처럼 적혀 있고, 이 표기일 때만 확인 없이 지나가 되돌리기를 막지 않는다. 그 밖의 표기는 읽지 못한 것으로 보고 멈춘다.
constraints의 pip 고정을 올리는 PR은 그 pip wheel을 담은 새 wheelhouse를 두 호스트에 발행해야 설치된다. root 소유가 아니거나 group/other 쓰기가 가능한 항목이 하나라도 있으면
거부한다. `--restart-backend`·`--allow-live`는 받되 무시한다(백엔드는 항상 재기동한다).
`--env-file`은 없어졌다.

**옛 workspace 별칭에서 넘어갈 때(NH-4 포함 release를 처음 설치할 때) 선행 단계** — 떠 있는 공용 plane이 아직 옛
`config/dagster-shared/workspace.yaml`을 붙이고 있으면, 설치 **전에 현재 release로** plane을 호스트 파일 bind로 다시 만든다:

```bash
for c in kor-travel-dagster-daemon kor-travel-dagster-webserver; do   # 컨테이너 이름은 이 호스트의 설치본 기준
  sudo docker inspect --format '{{range .Mounts}}{{if eq .Destination "/opt/dagster/dagster_home/workspace.yaml"}}{{.Source}}{{end}}{{end}}' "$c"
done                                                         # …/workspace.yaml이면 아래를 먼저
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl dagster-plane converge --dry-run   # 차이 확인
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl dagster-plane converge --confirm   # → …/workspace.<KTDM_HOST>.yaml
```

**운영 박스에서는 빌드하지 않는다(ADR-67).** 설치로 plane 이미지 태그(`kor-travel-dagster-host`)가 바뀌면 `--confirm` 전에
개발 장비(WSL)에서 빌드한 이미지를 옮겨 둔다 — 없거나 내용 label·arch가 맞지 않으면 `--confirm`은 아무것도 바꾸지 않고 거부한다.
`--dry-run`이 `images`에 이미지마다 `ready`/거부 사유를 싣는다. 절차는 §8.2 "host 이미지 운반".

설치기도 flip 전에 같은 것을 본다(`plane-binds` — 떠 있는 plane의 workspace bind 파일이 새 release에 없으면 "converge
먼저"로 거부). 자세한 converge 절차는 §8.2.

설치 뒤 확인과 실행 레지스트리 반영:

```bash
readlink /opt/kor-travel-docker-manager                       # ktdm-release-<sha>
sudo cat /opt/kor-travel-docker-manager/.ktdm-source-revision
systemctl is-active ktdm-backend && curl -fsS http://127.0.0.1:12901/health
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl pin rebind-execution \
  --expected-manager-revision "$SHA" --reason "manager install $SHA" --confirm
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl pin verify; echo $?   # 0
```

**롤백은 옛 sha를 다시 설치하는 것이다.** clone을 옛 sha로 옮기지 않고 지금 clone의 installer로 옛 sha를 설치한다. 옛 installer는
컨테이너가 쓰는 release를 보지 않고 지울 수 있다. 직전 release는
남아 있으므로 빌드 없이 표식을 재사용하고, 지금의 `.env`를 앞으로 복사하고, 그 release의 유닛을
다시 설치한다. 실행 레지스트리도 옛 revision으로 다시 묶는다.

```bash
sudo "$CLONE/scripts/install-ktdm-trusted-release" --expected-source-revision "$OLD_SHA" --wheelhouse "$WHEELHOUSE" "$CLONE"
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl pin rebind-execution \
  --expected-manager-revision "$OLD_SHA" --reason "manager rollback to $OLD_SHA" --confirm
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl pin verify; echo $?   # 0
```

- **지표 토큰을 요구하는 앱을 먼저 되돌린다.** `KTDM_METRICS_TOKEN`이 생기기 전의 sha로 내려갈 때는 PinVi와 geo를 먼저 앞 버전으로 되돌리고 Manager를 되돌린다.
  옛 Manager의 compose에는 PinVi와 geo의 토큰이 없어, 앱을 그대로 두면 지표가 닫힌다. Manager를 되돌린 직후 그 서버의 `prometheus`를 다시 만든다. root `.env`의 토큰은 지우지 않는다.
- **Map의 장소를 합친 뒤에는 문체부 수집 일정을 먼저 멈춘다.** 붙임 모드를 넘기지 않는 앞 버전으로 내려가면 모드가 `off`가 된다. 확인하는 방법은 [docker-management.md](docker-management.md) 7.4a에 있다.
- **패키지 업데이트 점검은 되돌리기도 막는다.** 업데이트가 돌고 있거나 30분 안에 시작하면 installer가 멈춘다. 되돌리는 도중에 containerd나 docker가 다시 시작하면
  더 나빠지기 때문이다. 업데이트가 끝난 뒤 다시 돌린다. 되돌릴 수 있는 시간이 필요하면 업데이트 예정 시각과 떨어진 때에 배포를 시작한다.
- **손으로 symlink를 넘기지 않는다.** 옛 release의 `.env` 사본에는 그 설치 때의 비밀·관리자 해시가
  들어 있다.
- **`manager_drift`는 rebind 한 번으로 끝난다.** `pin verify`가 `execution_binding manager_drift`(source pinset·두
  revision은 같고 trusted Manager revision만 다름)를 보이면 새로 설치한 sha로 `pin rebind-execution`만 한다 —
  중간에 설치했던 sha를 먼저 결박할 필요도, `rollback`·`rotate-pair`도 없다. Manager만 바뀐 설치는 컨테이너를
  바꾸지 않으므로 같은 pair 수렴(`rebuild-pinned --confirm`, 결과 `outcome: converged`)은 반영 단계가 아니라
  **확인** 단계다: 모든 재구축이 지나는 `prebuild_snapshot`의 C6c 후보 검사를 실제 `.env`로 통과하는지와
  컨테이너 재생성 0을 본다(ADR-56 설치 뒤에는 `KOR_TRAVEL_CONCIERGE_REPO_DIR`를 켠 채로). 웹 시작 명령을 바꾼 설치(#760)
  뒤 첫 수렴에서는 `pinvi-web` 하나만 한 번 다시 만들어진다. 단 compose가 빌드하는
  후보 이미지의 build 입력 label(`io.kor-travel-docker-manager.compose-build-sha256`)이 지금 render와 다르면 —
  그 label을 처음 싣는 설치(2026-11-02) 직후, `.env`의 build arg(`NEXT_PUBLIC_*`) 변경, build 절을 바꾸는 설치 —
  그 서비스를 다시 빌드하고 이미지 ID가 바뀌므로 결과는 `deployed`(정지·migration 전진을 거치는 전체 경로)다.
  그 실행은 확인 단계가 아니므로 시간을 잡아 돌린다.
- 옛 sha를 checkout한 clone에서 **그 sha의 installer를 돌리지 않는다.** I-2 이전 installer는 symlink
  레이아웃을 "deployment .env path must be canonical" 검사로 거부한다(해는 없다). I-1보다 낮게
  내려가려면 §3.0의 역전환을 먼저 한다.

**크래시 복구 상태기계는 없다.** revision 표식을 마지막에 쓰므로 표식 없는 release는 미완이고 다음
실행이 지우고 다시 만든다. flip 전에 멈추면 설치 root와 도는 backend는 그대로이고, 같은 명령을
다시 돌리면 된다. flip 뒤 backend가 뜨지 않거나 `/health`가 오지 않으면 installer는 롤백 명령을
출력하고 종료 코드 1로 끝난다.

### 3.0 한 번뿐인 레이아웃 전환 (평평한 설치본 → release symlink)

새 installer는 `/opt/kor-travel-docker-manager`가 symlink가 아니면 거부한다. 옛 installer가 만든
평평한 설치본은 아래 수동 절차로 **한 번** 옮긴다. 전제는 설치본이 I-1(ADR-51 D의 소비자 이전)
이상이라는 것이다 — I-1 전 코드는 symlink 설치 root를 거부한다. 검사 하나라도 실패하면 아무것도
바꾸지 않고 멈춘다(`set -euo pipefail`).

```bash
sudo bash -euo pipefail -c '
K=/opt/kor-travel-docker-manager
SHA=$(cat "$K/.ktdm-source-revision")
[[ $SHA =~ ^[0-9a-f]{40}$ ]]
[[ ! -e /var/lib/kor-travel-docker-manager/trusted-release-transaction.json ]]
[[ ! -e /opt/.kor-travel-docker-manager.stage && ! -e /opt/.kor-travel-docker-manager.rollback ]]
[[ -d $K && ! -L $K && ! -e /opt/ktdm-release-$SHA ]]
umask 077; exec 9>>/run/lock/kor-travel-docker-manager/global-mutation.lock; umask 022
flock -n 9
systemctl stop ktdm-backend
mv -T "$K" "/opt/ktdm-release-$SHA"
ln -s "ktdm-release-$SHA" "$K"
systemctl start ktdm-backend
readlink "$K"'
```

- `umask 077`은 필수다. 재부팅 뒤 lock 파일이 없을 때 0644로 생기면 다른 획득자가 0600·nlink 1이
  아니라며 재부팅 전까지 모든 mutation을 거부한다.
- 컨테이너는 건드리지 않는다. 디렉터리 이름만 바뀌므로 이미 붙은 bind는 그대로 돌고, bind 문자열
  (`/opt/kor-travel-docker-manager/...`)도 바뀌지 않는다. 단 폴더째 붙인 것은 그 release를 지우면 빈다(§3의 7번).
- 확인: `readlink /opt/kor-travel-docker-manager`, `/health`, `ktdctl pin verify` 0, M05 launcher
  preflight, 같은 pair 수렴(`run-pinned-rebuild-once`)에서 컨테이너 재생성 0. 새 release가 `docker-compose.yml`의 서비스 정의를 바꿨으면 첫 번째 수렴에서 그 서비스만 다시 만든다.

역전환(평평한 설치본으로 되돌리기 — 옛 installer로 I-1 아래로 내려갈 때만):

```bash
sudo bash -euo pipefail -c '
K=/opt/kor-travel-docker-manager
T=$(basename "$(readlink "$K")")
[[ $T =~ ^ktdm-release-[0-9a-f]{40}$ && -d /opt/$T ]]
umask 077; exec 9>>/run/lock/kor-travel-docker-manager/global-mutation.lock; umask 022
flock -n 9
systemctl stop ktdm-backend
rm "$K"
mv -T "/opt/$T" "$K"
systemctl start ktdm-backend'
```

**새 호스트(설치본이 아직 없다)**: installer는 설치 root symlink와 그 뒤의 `.env`를 전제한다. 빈
시작 release를 하나 만들어 준비한 `.env`를 넣고 가리킨 뒤 installer를 돌린다. 첫 설치가 끝나면
`ktdm-release-bootstrap`이 "직전 release"로 남는다(그 사이 롤백 대상은 없다). installer는 이 폴더를
지우지 않으므로, 두 번째 설치가 끝나면 손으로 지운다.

```bash
sudo install -d -o root -g root -m 0755 /opt/ktdm-release-bootstrap
sudo install -o root -g root -m 0600 <prepared-.env> /opt/ktdm-release-bootstrap/.env
sudo ln -s ktdm-release-bootstrap /opt/kor-travel-docker-manager
```

**release를 데이터 디스크에 두는 호스트**(루트 디스크가 작은 경우 — odroid). installer는 release root를 설치 root symlink에서 정한다:
상대 symlink면 `/opt`, **절대 symlink면 그 대상의 상위 디렉터리**다. 그 디렉터리까지의 모든 경로 성분은 root 소유·group/other 쓰기
없음·symlink 아님이어야 한다(installer가 검사하고 아니면 멈춘다). 데이터 디스크의 마운트 지점이 그 조건을 못 지키면(예: 0777) root
소유 디렉터리를 bind mount로 root 경로(`/srv/...`)에 붙인다. bootstrap release를 그 아래에 두고 절대 symlink로 가리킨다:

```bash
sudo install -d -o root -g root -m 0755 /srv/ktdm-releases/ktdm-release-bootstrap
sudo install -o root -g root -m 0600 <prepared-.env> /srv/ktdm-releases/ktdm-release-bootstrap/.env
sudo ln -s /srv/ktdm-releases/ktdm-release-bootstrap /opt/kor-travel-docker-manager
```

이후 설치는 같은 root(`/srv/ktdm-releases`)에 release를 만들고 절대 symlink로 넘기며, GC도 그 root 안에서만 한다.

### 3.1 Debian `poetry-core` build dependency를 포함한 wheelhouse 발행

trusted installer는 source의 backend를 오프라인으로 build해 설치하므로, wheelhouse에는 runtime
wheel뿐 아니라 build backend인 `poetry-core`도 있어야 한다. 이미 발행된 root-owned wheelhouse가
있으면 그대로 쓴다(n150). 새로 발행할 때는 root 소유 원본 wheelhouse(`--source-wheelhouse`, 필수)가
있고 target destination이 아직 없을 때만 destination을 **한 번** 발행한다 — 옛 installer가 설치본 안에
남기던 `.wheelhouse`는 ADR-51 D(I-2)부터 만들어지지 않는다.
이 최초 bootstrap에서는 user-owned source checkout의 파일을 `sudo`가 직접
실행해서는 안 된다. 먼저 root operator가 out-of-band release attestation으로 exact merged commit과
provisioning tool의 SHA-256을 승인하고, 아래처럼 exact Git blob을 root-owned temporary file로 복사·hash 검증한
뒤에만 실행한다.

```bash
# 아래 세 값은 release attestation에서 얻는다. working tree나 같은 clone에서 계산하지 않는다.
SOURCE_ROOT=<absolute-clean-checkout>
SOURCE_COMMIT=<exact-40-hex-merged-commit>
PROVISION_SCRIPT_SHA256=<attested-sha256-of-provision-script>
ROOT_STAGE_PARENT=/var/lib/kor-travel-docker-manager/trusted-tool-bootstrap
WHEELHOUSE_DESTINATION="/var/lib/kor-travel-docker-manager/wheelhouse-${SOURCE_COMMIT:0:12}"

set -euo pipefail
test "$(/usr/bin/git -C "${SOURCE_ROOT}" rev-parse HEAD)" = "${SOURCE_COMMIT}"
test -z "$(/usr/bin/git -C "${SOURCE_ROOT}" status --porcelain=v1)"
sudo -n /usr/bin/install -d -o root -g root -m 0700 "${ROOT_STAGE_PARENT}"
test "$(sudo -n /usr/bin/stat -c '%u:%a:%F' "${ROOT_STAGE_PARENT}")" = '0:700:directory'
test ! -e "${WHEELHOUSE_DESTINATION}"

stage_merged_tool() {
  local relative_path="$1"
  local expected_sha256="$2"
  local stage actual
  stage="$(sudo -n /usr/bin/mktemp -p "${ROOT_STAGE_PARENT}" '.ktdm-tool.XXXXXXXX.py')"
  if ! env -i PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
    /usr/bin/git --no-replace-objects -C "${SOURCE_ROOT}" --no-pager \
      show --no-textconv "${SOURCE_COMMIT}:${relative_path}" \
    | sudo -n /usr/bin/tee "${stage}" >/dev/null; then
    sudo -n /usr/bin/rm -f -- "${stage}"
    return 1
  fi
  if ! sudo -n /usr/bin/chown root:root "${stage}" \
    || ! sudo -n /usr/bin/chmod 0600 "${stage}" \
    || ! test "$(sudo -n /usr/bin/stat -c '%u:%a:%h:%F' "${stage}")" = '0:600:1:regular file'; then
    sudo -n /usr/bin/rm -f -- "${stage}"
    return 1
  fi
  actual="$(sudo -n /usr/bin/sha256sum "${stage}" | /usr/bin/awk '{print $1}')"
  if [[ "${actual}" != "${expected_sha256}" ]]; then
    sudo -n /usr/bin/rm -f -- "${stage}"
    return 1
  fi
  printf '%s\n' "${stage}"
}

STAGED_PROVISION=''
cleanup_staged_tools() {
  [[ -z "${STAGED_PROVISION}" ]] || sudo -n /usr/bin/rm -f -- "${STAGED_PROVISION}"
}
trap cleanup_staged_tools EXIT
STAGED_PROVISION="$(stage_merged_tool \
  scripts/provision-ktdm-offline-wheelhouse.py "${PROVISION_SCRIPT_SHA256}")"

sudo -n /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8 \
  /usr/bin/python3 -I -S "${STAGED_PROVISION}" \
  --source-wheelhouse <root-owned-source-wheelhouse> \
  --destination-wheelhouse "${WHEELHOUSE_DESTINATION}"
```

이 도구는 network·PyPI·user-writable 입력을 사용하지 않는다. source wheel과 모든 ancestor가
root-owned/non-writable인지, Debian `python3-poetry-core`가 설치됐고 `dpkg --verify`가 깨끗한지를
확인한 뒤 설치된 Debian package에서 pure-Python `poetry_core-<version>-py3-none-any.whl`를 만든다.
발행 directory에는 source wheel SHA와 생성 wheel SHA만 담은 비밀 비포함 provenance manifest가 함께
생기며, temporary directory를 fsync한 뒤 atomic publish한다. 이 manifest는 발행 시점의 audit record다.
기존 destination을 덮어쓰지 않고, crash 뒤 남은
`.wheelhouse.stage.*` 또는 이미 있는 destination이 있으면 자동 삭제·재발행하지 않고 중단해 조사한다.
source wheelhouse에 filename·version·대소문자가 무엇이든 `poetry-core` candidate가 이미 있으면 Debian
provenance wheel과 pip 선택이 섞이지 않도록 역시 중단한다.

기본 `/var/lib/kor-travel-docker-manager/wheelhouse`가 다른 release·operator의 artifact로 이미 존재하고
같은 issuance provenance를 증명할 수 없다면, 이를 삭제·수정·채택하지 않는다. 위 예시처럼 exact merged
commit을 포함한 새 root-owned destination을 선택하고, provisioner와 installer에 같은 explicit path를
전달한다. 이 경로도 pre-existing이면 새 이름을 정해 다시 root operator attestation을 받아야 한다.

wheel을 인터넷에서 내려받거나, home/user-writable 경로에서 복사하거나, `pip install`로 wheelhouse를
수정해서는 안 된다. 예외는 아래 "arm64 호스트" 절차 하나뿐이다(소유자 승인 2026-10-17 — 컴파일 wheel만,
n150과 같은 버전만). `dpkg --verify` 실패, package metadata 불일치, source/destination 권한 drift도
모두 installer 재시도보다 먼저 해결해야 할 fail-close 조건이다.

원본 wheelhouse는 poetry-core wheel이 **없는** root 소유 디렉터리여야 한다(도구가 원본에 poetry-core가
있으면 섞이지 않게 멈춘다). 발행된 wheelhouse에서 다시 만들 때는 `poetry_core-*.whl`을 뺀 사본을 root
소유 0755 디렉터리로 만들어 원본으로 준다. 새 destination을 발행했으면 installer에
`--wheelhouse "${WHEELHOUSE_DESTINATION}"`로 넘긴다.

#### arm64 호스트(odroid) — 원본 wheelhouse 만들기

n150 wheelhouse는 amd64라 그대로 쓸 수 없다. 2026-10-17 기준 n150 wheelhouse 25개 중 컴파일 wheel은 5개(`charset_normalizer`·
`greenlet`·`pydantic_core`·`pyyaml`·`sqlalchemy`, 모두 `cp314-…-x86_64`)이고, 나머지는 `py3-none-any`(그중 하나는 provisioner가
만든 `poetry_core`)다. 그래서 arm64 호스트의 원본 wheelhouse는 **pure wheel은 n150에서 복사·SHA-256 대조**, **컴파일 wheel만 그
호스트에서 n150과 같은 버전으로 root가 받는다**. 그 뒤는 위 provisioner·installer 절차와 같다.

전제: 그 호스트의 `python3`가 n150과 **같은 minor**다(`cp314` — odroid 3.14.4). 다르면 컴파일 wheel tag가 맞지 않고, pure wheel의
의존 조건도 달라질 수 있으므로 멈춘다. Debian `python3-poetry-core`는 apt로 설치한다(provisioner가 `dpkg --verify`로 확인한다).
`python3 -m pip --version`이 돌아야 한다(`download`만 쓴다 — 시스템 site-packages에 설치하지 않는다).

```bash
SRC=/var/lib/kor-travel-docker-manager/wheelhouse-src-arm64   # root 0755, poetry_core 없음
# n150(root): poetry_core를 뺀 목록과 pure wheel의 SHA-256을 만든다.
sudo -n sh -c 'cd /var/lib/kor-travel-docker-manager/wheelhouse && ls | grep -v "^poetry_core-" | sort' > n150-wheels.txt
grep -- '-none-any\.whl$' n150-wheels.txt \
  | sudo -n sh -c 'cd /var/lib/kor-travel-docker-manager/wheelhouse && xargs sha256sum' > n150-pure.sha256
# 그 호스트(root): 원본 디렉터리를 root 소유로 만든다.
sudo -n install -d -o root -g root -m 0755 "${SRC}"
# ① pure wheel: n150 파일을 옮겨 root 0644로 두고, n150에서 만든 SHA-256과 대조한다(하나라도 다르면 멈춘다).
sudo -n install -o root -g root -m 0644 <n150에서-옮긴-pure-wheel들> "${SRC}/"
(cd "${SRC}" && sudo -n sha256sum -c --strict "${OLDPWD}/n150-pure.sha256")
# ② 컴파일 wheel: n150 파일 이름에서 이름==버전을 얻어, 그 호스트에서 바이너리만·의존 없이 받는다.
grep -v -- '-none-any\.whl$' n150-wheels.txt | while read -r f; do
  IFS=- read -r name ver _ <<<"${f}"
  sudo -n env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
    /usr/bin/python3 -m pip download --no-cache-dir --only-binary=:all: --no-deps -d "${SRC}" "${name}==${ver}"
done
sudo -n chown root:root "${SRC}"/*.whl && sudo -n chmod 0644 "${SRC}"/*.whl
# 대조: 배포판 이름·버전 집합이 n150(poetry_core 제외)과 같다(개수 포함). 받은 컴파일 wheel의 SHA-256은 기록해 둔다.
diff <(cut -d- -f1,2 n150-wheels.txt | tr A-Z a-z) \
     <(sudo -n ls "${SRC}" | grep '\.whl$' | cut -d- -f1,2 | tr A-Z a-z | sort)
sudo -n sha256sum "${SRC}"/*.whl | grep -v -- '-none-any\.whl$'
```

규칙:
- `--only-binary=:all:`(sdist를 빌드하지 않는다)와 `--no-deps`(n150에 없는 패키지를 들이지 않는다)를 반드시 붙인다. 위 diff가
  비어 있지 않으면 멈춘다. 받을 수 없는 버전이 있으면(aarch64 wheel 미배포) 다른 버전으로 바꾸지 말고 멈춘다 — 버전은 lock이 정한다.
- 원본에는 `poetry_core-*`를 넣지 않는다(provisioner가 섞임을 거부한다). 그 뒤 provisioner를 `--source-wheelhouse "${SRC}"`로 돌리고,
  발행된 destination을 installer `--wheelhouse`로 넘긴다.
- n150 wheelhouse가 바뀌면(lock 변경) 이 원본도 같은 절차로 **새 디렉터리**에 다시 만든다. 기존 디렉터리를 고치지 않는다.

### 3.2 백엔드 서비스

백엔드는 systemd 유닛(`deploy/systemd/ktdm-backend.service`)으로 돈다. installer가 설치·enable하고
설치 때마다 재기동한다. 재부팅·크래시 복구는 systemd가 소유한다(`Restart=always`). 로그는
journald(`journalctl -u ktdm-backend`)가 정본이다. 백엔드 자체의 월간 로테이션 파일
(`backend/logs/`)은 release 안에 있으므로 그 release가 지워질 때 함께 사라진다.

```bash
sudo systemctl status ktdm-backend --no-pager   # active (running) 확인
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12901/health   # 200
```

유닛이 아직 없는 호스트(rehearsal 등)의 폴백만 nohup을 쓴다:

```bash
cd /opt/kor-travel-docker-manager/backend
nohup setsid env PYTHONPATH=src .venv/bin/python \
  -m uvicorn kor_travel_docker_manager.main:app --host 0.0.0.0 --port 12901 \
  > /tmp/ktdm_backend.log 2>&1 &
```

### 3.w 주기 백업 cron과 `KTDM_HOST` (필수 — 운영 설치본)

#477(ADR-58) 이후 운영 설치본의 `ktdctl`은 자기 호스트를 정해야 돈다. 값의 출처는 **비어 있지 않은 프로세스
env `KTDM_HOST` → root `.env`의 `KTDM_HOST`** 순이다. root `.env`는 `root:root 0600`이라 **비-root cron 계정
(n150은 `digitie`)은 그 파일을 읽지 못한다** — 그래서 `run-standalone-backup.sh`를 부르는 crontab에는 호스트마다
환경 줄로 `KTDM_HOST=<host>`를 넣는다. `<host>`는 `config/docker-targets.yml`의 `hosts` 키이고 그 주소가 이
호스트에 할당돼 있어야 한다(아니면 `KTDM_HOST address is not assigned to this host`).

시각은 서버 시간대로 적는다. Debian·Ubuntu의 cron은 `CRON_TZ`를 읽지 않으므로 넣어도 시각이 바뀌지 않는다. 두 운영 서버는 UTC라서 아래 시각도 UTC다.

```text
KTDM_HOST=n150
30 3 * * * KTDM_BACKUP_ROOT=... /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh concierge 7 >>.../concierge.log 2>&1
```

- 빠지면 wrapper가 ktdctl을 부르기 전에 `Manager root .env is unreadable by this user (<path>); set KTDM_HOST
  in the process environment`로 exit 2다(ktdctl도 같은 사유로 거부한다). `.env`의 내용은 출력하지 않는다.
- 같은 규칙이 비-root로 부르는 모든 ktdctl에 적용된다. root(`sudo ktdctl …`)는 `.env`를 읽으므로 따로 줄 필요가 없다.
- 확인: cron 계정으로 같은 env·같은 경로로 `ktdctl targets validate --json`을 한 번 돌려 `"host"`가 이 호스트인지 본다.

### 3.x 백업에 담지 않는 행

`pinvi`의 `app.car_*`와 `transport`의 `public.my_car_*`는 테이블 정의만 담고 행은 담지 않는다. 내 차 연결의 토큰과 차 정보라서,
백업에 남으면 사용자가 끊은 연결이 복원으로 되살아난다. 복원한 뒤에는 사용자가 차를 다시 연결해야 한다. 목록은 `standalone_backup.py`의
`EXCLUDED_TABLE_DATA` 하나이고, 주기 백업과 복원 도구가 만드는 백업이 함께 쓴다. 내 차를 켜기 전에 이 변경을 먼저 설치한다.

- **복원하기 전에** 앱의 명령으로 모든 연결을 끊는다. 먼저 끊지 않으면 현대자동차에 토큰이 남는데, 행이 없어져 나중에는 해지할 수 없다.
  명령은 PinVi의 `docs/integrations/my-car.md`와 Transport의 `docs/runbooks/my-car.md`에 있다.
- **복원 도구가 남기는 교체 전 DB에는 행이 그대로 있다.** 그 DB로 되돌리면 그사이 끊은 연결도 되살아나므로, 되돌린 뒤 다시 모두 끊는다.
- 다른 테이블이 이 테이블을 외래 키로 가리키면 복원이 실패한다. 그런 테이블을 만들지 않는다.

### 3.x 백업 산출물을 UI와 cron이 공유할 때 (선택 — UI에서도 만들 때만)

`POST /api/v1/backups/{role}`이 생기면서 백업을 만드는 주체가 UI와 cron 둘이 된다. 두
주체가 서로의 산출물을 읽고 지우려면 **디렉터리** 쓰기 권한이 필요하다(unlink는 파일이
아니라 디렉터리 권한이다).

```bash
sudo groupadd ktdm-backup
sudo usermod -aG ktdm-backup <backend-user>
sudo usermod -aG ktdm-backup <cron-user>
sudo chgrp -R ktdm-backup "$KTDM_BACKUP_ROOT"
# 디렉터리만 2770. `-R 2770`은 dump 파일까지 group-writable로 만들어 0640 정책과 어긋난다.
sudo find "$KTDM_BACKUP_ROOT" -type d -exec chmod 2770 {} +
sudo find "$KTDM_BACKUP_ROOT" -type f -exec chmod 0640 {} +
# .env에 그룹 이름을 선언한다.
#   KTDM_BACKUP_SHARED_GROUP=ktdm-backup
# cron 계정의 crontab에도 같은 값을 백업 줄 위 환경 줄로 넣는다(ktdctl이 .env에서 읽는 값은 KTDM_HOST 하나뿐이다).
#   KTDM_BACKUP_SHARED_GROUP=ktdm-backup
```

**보조 그룹 변경은 backend 프로세스를 재기동해야 반영된다.** 선언하지 않으면 기존
`0700`/`0600` 그대로이고, 전제가 깨져 있으면 백업이 시작되지 않고 복구 명령과 함께
거부한다.

선언하지 않으면 UI 생성(`POST /api/v1/backups/{role}`)은 backend 계정이 그 role 디렉터리(없으면
그 부모)의 주인일 때만 된다. 다른 계정(cron)의 디렉터리면 409로 거부한다 — UI가 쓴 `0600`
산출물을 그 계정이 읽지도 치우지도 못해 주기 백업이 깨지기 때문이다. backend와 cron이 다른 계정으로
같은 `KTDM_BACKUP_ROOT`를 쓰는 호스트(n150)에서 UI로도 만들고 싶을 때 이 절을 한다. 하지 않으면 UI
생성만 거절되고 cron은 그대로다 — n150은 하지 않는다. 해도 role의 **첫** 백업(role 디렉터리가 아직 없을 때)은
UI에서 409다 — 그 디렉터리는 cron 계정이 만들어야 한다. cron 계정도 그룹에 넣는다(빠지면 UI가 만든 manifest를
cron의 `gc`가 읽지 못한다). 순서는 `docs/docker-management.md` "transport 주기 백업 — 실패를 누가 보는가".

### 3.y 관리자 비밀번호 변경

이제 대시보드의 "인증 및 공개 API 키" 패널에서 바꾼다. `.env`의
`KTDM_ADMIN_PASSWORD_HASH` **한 줄만** 다시 쓰고, 재기동 없이 즉시 적용되며 진행 중인
세션은 끊기지 않는다.

화면은 재구축 상태를 이유로 변경을 막지 않는다. 종전에는 재구축 journal이 `.env` 해시를
동결하고 재개 때 대조했으므로, 미종결 journal이 있으면 화면이 변경을 막거나 명시 문구
입력을 요구했다. ADR-51 뒤 배포는 재개하지 않고 처음부터 다시 돌며 `.env`를 동결하지
않으므로 막을 것이 없다 — 그 가드(`GET /api/v1/admin/password/preflight`)와 승인 입력은
ADR-51 B3에서 지웠다. 다만 `.env` 파일을 다시 쓰는 것이므로, rehearsal·production에서는
그 재작성이 host 변경 lock(3.z)을 잡는다(ADR-51 C-2). 재구축·M05·설치·다른 변경이 lock을
쥔 동안에는 409 `MANAGER_MUTATION_ACTIVE`로 거절되고 `.env`는 그대로다 — 끝난 뒤 다시
시도한다.

`.env`가 root `0600`인데 backend가 비-root로 돌면 이 기능은 `ENV_NOT_WRITABLE`로
거부한다. **권한을 완화하지 마라** — 그 권한이 이 파일의 유일한 보호다. backend를 해당
소유자 권한으로 재기동하거나 SSH에서 해시를 직접 교체한다.

### 3.z host mutation lease 디렉터리는 부팅 시점에 만든다

`KTDM_DEPLOYMENT_ENVIRONMENT`가 `local`이 아니면(`production`·`rehearsal`·미지정 모두)
**모든** Manager mutation은 host 변경 lock
`/run/lock/kor-travel-docker-manager/global-mutation.lock`(G) 하나를 지난다
(`manager_mutation_lock_path`, ADR-51 C-2·C-3). 경로는 `.env` 파일 값으로 정하고 프로세스
환경으로 채우지 않는다 — 단 프로세스 환경의 모드가 명시적으로 local이 아니면 G다(더 엄격하게만). UI의 컨테이너 조작·설정·초기화,
관리자 비밀번호 변경, `ktdctl compose-boundary activate-concierge`, `ktdctl pin`
mutator, 재구축·M05·installer launcher가 전부 같은 lock이다(일부러 뺀 것 — 백업·offbox
동기화·핀 요청 제안·transport 컨테이너 — 은 `docs/decisions.md` ADR-51 "C 범위"). 경합이면
기다리지 않고 거절한다 — API는 409 `MANAGER_MUTATION_ACTIVE`, CLI는 종료 코드 2다.
재구축(1~2시간)·M05(그보다 길다)·설치가 도는 동안 화면 변경이 전부 409인 것은 설계다.
반대로 화면 요청·비밀번호 변경이 G를 몇 ms 쥔 바로 그 순간 시작한 launcher(chain17 등)는
기다리지 않고 실패하므로 다시 돌린다.
`$HOME/.local/state/...` 개발 lock은 비root 개발용 `local`에만 남는다. 경로 override
(`KTDM_C6C_DEPLOYMENT_LOCK`)는 ADR-51 C-3에서 없앴다.

G를 잡는 backend는 root여야 한다(디렉터리 `0700 root:root`). installer는 설치할 때마다 backend를
재기동하므로 옛 코드의 backend가 옛 lock을 잡은 채 남지 않는다.

재구축도 G 하나만 잡는다 — 따로 잡던 `pinned-runtime-rebuild.lock`(P)은 ADR-51 C-3에서
없앴다. launcher가 G를 쥐고 fd를 물려주면 `rebuild-pinned`는 그 fd를 검증해 그대로 쓴다.
rehearsal 호스트도 이 디렉터리를 쓰므로 이 절은 비운영 호스트에도 적용된다.

Debian 계열의 `/run/lock`은 `1777` sticky다(n150 실측 `drwxrwxrwt root:root`). Manager가
런타임에 이 디렉터리를 처음 만드는 구조라면, 재부팅 직후 비특권 로컬 사용자가 같은 이름을
선점할 수 있다. 그러면 소유자·mode 검증이 실패해 **모든 컨테이너 mutation이 다음
재부팅까지 거부**되고, sticky bit 때문에 정리도 root만 할 수 있다. `/run/lock`은 tmpfs라
디렉터리가 재부팅마다 사라지므로, 이 창은 부팅할 때마다 다시 열린다.

**이 창은 코드로 닫히지 않는다.** 런타임 검증을 아무리 조여도 "먼저 만든 쪽이 이긴다"는
성질은 남는다. 부팅 시점에 이미 존재하게 만드는 것만이 닫는다.

`scripts/install-ktdm-trusted-release`가 설치할 때마다 아래를 자동으로 수행한다(flip 전 — 실패하면
설치가 멈추고 live는 그대로다). 사람이 기억해야 하는 절차가 아니다.

```bash
install -T -o root -g root -m 0644 \
  /opt/ktdm-release-<sha>/deploy/tmpfiles.d/kor-travel-docker-manager.conf \
  /usr/lib/tmpfiles.d/kor-travel-docker-manager.conf
systemd-tmpfiles --create /usr/lib/tmpfiles.d/kor-travel-docker-manager.conf
```

installer 자신도 G를 잡기 전에 `install -d -o root -g root -m 0700`으로 이 디렉터리를 바로잡는다.
선점된 호스트에서 심어 둔 lock 파일은 소유자·mode·nlink 검사가 거부하므로 설치가 멈춘다 — 아래
`ls -la`로 보고 root로 지운 뒤 다시 돌린다.

설치 뒤 확인:

```bash
ls -l /usr/lib/tmpfiles.d/kor-travel-docker-manager.conf
sudo ls -la /run/lock/kor-travel-docker-manager     # -ld가 아니라 -la로 본다
```

`ls -la`인 이유: tmpfiles의 `d` 타입은 기존 디렉터리의 **소유자와 mode만 바로잡고 내용은
지우지 않는다.** 이미 선점된 호스트에서 `--create`를 돌리면 디렉터리는 `drwx------ root
root`로 깨끗해 보이지만 침입자가 심어 둔 파일이 남는다. lock fd 검증(`st_uid == 0`,
`nlink == 1`, `0600`)이 fail-close로 잡지만, 눈으로도 확인한다.

설치 직후 정상 상태는 **빈 디렉터리**다. tmpfiles는 디렉터리만 만든다.

```
drwx------ 2 root root ...  .
drwxrwxrwt 5 root root ...  ..
```

lock 파일은 나중에 생긴다 — `global-mutation.lock`은 첫 mutation 때 처음 온 획득자가
만든다. tmpfs라 재부팅하면 사라진다. 즉 **비어 있다고 해서 설치가 실패한 것이 아니다.**
가동 중 상태는 이렇다.

```
drwx------ 2 root root ...  .
drwxrwxrwt 5 root root ...  ..
-rw------- 1 root root ...  global-mutation.lock
```

ADR-51 C-3 이전 release가 남긴 `pinned-runtime-rebuild.lock`이 보일 수 있다. 이제 아무도
잡지 않으므로 `sudo lslocks`에 보이지 않을 때 root로 지워도 되고, 재부팅하면 사라진다.

`root` 이외가 소유한 항목이 보이면 선점된 것이다.

**trusted installer를 쓰지 않는 호스트**(2절의 rsync 배포본, rehearsal 등)에는 `deploy/`
트리도 installer도 없다. 그런 호스트에서는 위 두 명령을 저장소 체크아웃에서 한 번 직접
실행한다. 유닛 자체는 release와 무관하므로 재설치할 필요가 없다.

**release 밖에 남는 설치 산출물**: `/etc`의 세 파일 — 이 tmpfiles 유닛,
`/etc/systemd/system/ktdm-backend.service`·`ktdm-frontend.service`(3절·4절),
`/etc/logrotate.d/kor-travel-docker-manager`(백업 로그 로테이션, `KTDM_BACKUP_ROOT` 선언
시) — 과 `/var/lib`의 상태 트리 — `/var/lib/kor-travel-docker-manager`(state root·
registry)와 `/var/lib/kor-travel-docker-manager-requests`(회전 요청). `/etc`의 세 파일은
설치할 때마다(롤백 설치 포함) 그 release에서 다시 쓴다. state/registry는 의도된 영속 상태다. tmpfiles 유닛을 완전히 제거하려면 다음과 같이 한다.

```bash
sudo rm -f /usr/lib/tmpfiles.d/kor-travel-docker-manager.conf
sudo rm -rf /run/lock/kor-travel-docker-manager   # 진행 중인 mutation이 없을 때만
```

제거하면 lease 디렉터리는 다시 런타임에 생성되고 부팅마다 선점 창이 열린다.

> **백엔드는 계속 root로 돈다.** 이 절은 lease 디렉터리의 생성 시점만 다룬다. 전용 서비스
> 계정 전환은 `docs/tasks.md`의 `NONROOT-BACKEND`로 분리했다 — ADR-41의 "기각한 설계"
> 절에 왜 환경변수 기반 seam이 계약이 되지 못하는지 기록해 두었다.

## 4. 프론트엔드 (Next.js, :12905)

**운영 박스(n150·odroid)에서는 `npm ci`·`next build`를 하지 않는다**(소유자 결정 2026-11-24, ADR-67과 같은 원칙).
빌드는 Windows 개발 장비의 WSL에서 고정 Node 컨테이너로 하고, 운영 박스는 완성된 frontend 디렉터리(`.next`·
`node_modules` 포함)를 받아 디렉터리째 바꾸고 재기동만 한다. 운영 박스의 디스크 대기·CPU·npm registry 접근을 쓰지 않게
하려는 것이다. 아래는 2026-11-25 n150 배포에서 실제로 쓴 절차다.

`NEXT_PUBLIC_*`(`NEXT_PUBLIC_BACKEND_URL` 등)은 빌드 타임에 번들로 인라인된다. 그래서 WSL 빌드에는 **운영**
`frontend/.env.production`이 있어야 하고, 개발용 env로 만든 번들(로컬 검증 빌드)을 운영에 옮기지 않는다.

1. **소스 고정(WSL).** 머지된 40자리 SHA에서 frontend만 빈 작업 디렉터리로 푼다. working tree의 미추적 파일이나
   `.env.local`(`.env.production`을 덮어쓴다)이 섞이지 않게 `git archive`를 쓴다.
   ```bash
   git archive <SHA> frontend | tar -x -C <작업 디렉터리>
   ```
2. **운영 env 사본(WSL).** 운영 박스의 `frontend/.env.production`을 화면에 출력하지 않고 작업 디렉터리에 0600 사본으로
   가져온다(예: `umask 077` 뒤 ssh로 받아 파일로 리다이렉트). 값을 로그·터미널에 내지 않는다.
3. **빌드(WSL Docker).** `frontend/package.json`의 `engines`와 같은 Node `26.15.1`·npm `12.2.3`에서 한다
   (`.npmrc`가 engine-strict라 패치 버전이 달라도 `npm ci`가 실패한다).
   ```bash
   docker run --rm --platform linux/amd64 -v <작업 디렉터리>/frontend:/app -w /app node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e bash -c '
     npm install --global npm@12.2.3 &&
     npm ci --engine-strict &&
     npm run check:dependencies &&
     npm run build'          # = next build
   ```
   빌드가 끝나면 **바로 env 사본을 지운다**. 아래 tar에도 env 파일을 넣지 않는다.
   위 예시는 n150이다. 별도 승인된 odroid 프론트엔드는 linux/arm64로 바꿔 따로 빌드한다. 운영 박스와 CPU arch가 같아야 한다(n150은 amd64 — `node_modules`의 native 부품이 arch를 탄다).
4. **운반과 대조.** 빌드한 `frontend` 디렉터리를 tar로 묶어 운영 박스로 옮긴다. 개발 장비에서 tar의 SHA-256과
   파일별 sha256 manifest(`find frontend -type f -print0 | sort -z | xargs -0 sha256sum`)를 만들고, 운영 박스에서 새
   staging 디렉터리에 푼 뒤 같은 manifest를 다시 만들어 **양쪽이 같을 때만** 다음으로 간다. `.next/BUILD_ID`도 기록해 둔다.
   staging은 frontend 유닛 계정(`KTDM_FRONTEND_SERVICE_USER`)으로 풀어 그 계정 소유가 되게 한다.
5. **교체.** 기존 frontend 디렉터리의 env 파일(`.env.production` 등)을 staging에 그대로 옮겨 둔 뒤, 기존 디렉터리를
   `<frontend 디렉터리>.previous-<이전 SHA>-<시각>`으로 이름만 바꿔 **보존**하고 staging을 `<frontend 디렉터리>`
   (`KTDM_FRONTEND_APP_DIR`) 자리로 옮긴다. 도는 프로세스는 재기동 전까지 옛 디렉터리를 계속 쓴다.
6. **재기동.** 운영 박스의 IO 정체 검사(io-guard)가 0일 때만 `sudo systemctl restart ktdm-frontend`.
7. **확인.** `systemctl is-active ktdm-frontend`, 무인증 `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12905/`
   = 200(로그인 화면), 운영 디렉터리의 `.next/BUILD_ID`가 4에서 기록한 값과 같은지 본다. 그다음 §6의 브라우저 확인.

**되돌리기**: 바꾼 디렉터리를 옆으로 치우고 `.previous-<이전 SHA>-<시각>`을 `<frontend 디렉터리>` 자리로 되돌린 뒤
`sudo systemctl restart ktdm-frontend`, 같은 확인. 다시 빌드하지 않는다.

frontend 소스(`frontend/`)가 이전 배포와 바이트가 같으면 빌드·교체하지 않고 기존 빌드를 그대로 쓴다. 운영 박스에서
`npm run start`를 돌리는 Node·npm은 유닛의 `KTDM_FRONTEND_NPM`이 정한다 — 빌드 runtime과의 정렬은
[`frontend-toolchain.md`](frontend-toolchain.md).

프론트엔드 유닛은 계정명·경로가 host 민감 정보라 템플릿
(`deploy/systemd/ktdm-frontend.service.template`)이며, installer가 root 소유 `.env`의
아래 키로 렌더링해 설치한다. 두 필수 키가 없으면 유닛을 설치하지 않고(이미 있던 유닛은 disable·삭제)
stderr에 한 줄 남긴다. 값이 틀리면(root 계정, 안전하지 않은 경로, root 소유가 아닌 npm) 설치가
flip 전에 멈춘다. npm은 root 소유여야 한다 — 다른 계정 소유면 그 계정 침해가 이 서비스 계정 실행으로
이어진다.

```bash
# .env (root 0600)
KTDM_FRONTEND_SERVICE_USER=<프론트엔드를 소유·실행할 비root 계정>
KTDM_FRONTEND_APP_DIR=<frontend 디렉터리 절대 경로>
KTDM_FRONTEND_NPM=<npm 절대 경로, 생략 시 /usr/local/bin/npm>
```

프론트엔드는 root 권한이 전혀 필요 없다 — 과거 nohup 방식이 root로 띄우던 것은
불필요한 권한 확대였고, 유닛은 반드시 비root 계정으로 지정한다. 유닛 미설치 호스트의
폴백: `nohup setsid npm run start > /tmp/ktdm_frontend.log 2>&1 &`

## 5. 공개 도메인 라우팅 (네트워크 인프라 — 저장소 밖)

운영 공개 도메인은 DDNS로 공인 IP에 연결된다. 게이트웨이/리버스 프록시(또는 포트포워딩)에서 아래를
운영 호스트의 앱 포트로 라우팅해야 외부 접근이 완성된다.

| 공개 도메인 | → 운영 호스트 포트 |
|---|---|
| `manager.<domain>` (대시보드) | `:12905` |
| `manager-api.<domain>` (API) | `:12901` |

이 라우팅이 없으면 대시보드(prod 빌드)가 API(`manager-api.*`)에 닿지 못한다. 라우팅 설정은 라우터/프록시
인프라 영역이며 이 저장소 범위 밖이다.

**odroid 전환 뒤의 backend(계획 — ADR-58 proposed, 미구현).** 포트는 그대로이고 host만 `.14 → .13`으로 바뀐다. 전환표는
§9.4 — §9.2 전체 순서의 consumer 전환 단계(transport 5 → weather 7 → geo 9)마다 그 서비스의 n150 컨테이너가 **stop인 상태에서**
§9.2 target당 절차 ④의 **내부 consumer run 게이트**(Map geocode/transport export/PinVi ETL 1 run — 이 호출은 HAProxy를 거치지 않는다)를
통과한 뒤 backend를 `.13`으로 바꾸고, 바꾼 **뒤에** 공개 host 200을 확인한다(§9.5 — backend가 아직 `.14`인 동안 n150 컨테이너를 stop하면
공개 host는 503이라 "stop 상태에서 공개 200"은 성립하지 않는다). 위 표의 `manager.*`/`manager-api.*`는 n150 Manager 것이며 odroid
Manager용 공개 host는 §14-29 결정((가) backend만이면 없음) 전까지 두지 않는다.

### 5.1 신뢰 프록시 설정 (필수 — 로그인 rate limit 정상 동작)

엣지 프록시(HAProxy 등) 뒤에서 백엔드는 모든 공개 트래픽을 프록시의 소켓 IP 하나로 본다.
로그인 실패는 접속 주소마다 센다. 프록시를 신뢰하도록 설정하지 않으면 주소를 알 수 없어 **모두 함께 센다**.
이때는 남의 실패로 관리자의 로그인·비밀번호 변경이 429로 막힐 수 있다. 그래서 아래
두 값은 **선택이 아니라 필수**다.

```bash
# .env — 엣지 프록시의 IP를 exact /32 로, 그리고 secret 헤더를 함께 쓴다.
KTDM_TRUSTED_PROXY_CIDRS=<프록시 IP>/32
KTDM_TRUSTED_PROXY_SECRET=<프록시가 주입하는 헤더 시크릿>
```

- **exact /32(IPv6는 /128)를 쓴다.** `/24` 같은 광역 CIDR은 그 대역의 다른 LAN 피어가
  `X-Forwarded-For`를 위조해 rate limit을 우회하게 한다.
- **secret을 반드시 함께 쓴다.** CIDR만으로는 host 네트워크의 로컬 프로세스가 loopback
  출처로 `X-Forwarded-*`를 위조할 수 있다. 프록시가 매 요청에 이 시크릿 헤더를 주입하고,
  백엔드는 그 일치까지 확인해야 XFF를 신뢰한다.
- 엣지(HAProxy 등)에도 소스 IP별 연결 수 제한을 두어 이 저장소의 durable 로그인 한도와
  이중으로 방어한다.

설정이 빠져 있으면 대시보드의 **배포 사전 점검**(`login_rate_limit_proxy` 체크)이
설치된 release에서 `warn`으로 노출하고, rate-limit 429 감사 행에는 `shared_ip_bucket` 사실이
기록된다.

## 6. 검증

```bash
curl -s http://127.0.0.1:12901/health                  # {"status":"ok"}
curl -s -o /dev/null -w '%{http_code}\n' \
  -H 'Origin: https://manager.<domain>' \
  http://127.0.0.1:12901/api/v1/containers # 허용 Origin이지만 인증 없으면 401
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12905/   # 200
```

공개 라우팅 완료 후에는 브라우저에서 `https://manager.<domain>`에 접속해 관리자 로그인 → 대시보드와
컨테이너 상태 표시 → 로그아웃 → 로그인 화면 전환을 확인한다. 로그아웃 뒤 WebSocket 재연결 루프가
없는지도 확인한다. API curl은 인증 없는 경계 확인용이며, 인증된 컨테이너 목록 검증을 대신하지 않는다.

## 7. concierge UI는 prod에서 프로덕션 빌드로 구동 (중요)

`kor-travel-concierge-ui`는 canonical Compose에서 프로덕션 빌드(`next build` + `next start`)로만 구동한다.
dev 모드는 원격/리버스 프록시 접속에서 HMR WebSocket 실패와 hydration 정지를 만들 수 있어 운영 경계에서
허용하지 않는다. 컨테이너 시작은 password hash·session secret·proxy secret이 비었거나 secret 길이가 짧으면
fail-close하고, 기본 `build` 모드는 통과할 때만 build 뒤 `next start`로 전환한다.
이미지에 `server.js`가 있으면(실행 파일만 담은 이미지) `build` 모드도 다시 빌드하지 않는다. 이때 실행 env로 준
`NEXT_PUBLIC_API_BASE_URL`은 무시되므로, 바꾸려면 이미지를 새로 빌드한다.
공식 재생성 경로에서만 아래의 `prebuilt` 모드를 명시해 이미지에 들어 있는 정상 빌드를 재사용할 수 있다.

Manager의 C6c는 raw Compose와 resolved Compose 양쪽에서 다음을 강제한다.

- `kor-travel-concierge-ui`에 `env_file`이 없고, UI environment가 정확한 allowlist다. provider/LLM/search 키가
  섞인 Concierge 전체 `.env`는 browser-facing UI process에 전달하지 않는다.
- BFF `BACKEND_ORIGIN`은 canonical loopback API 주소에 고정하며 public API base는 빈 same-origin BFF다.
- API와 UI는 raw Compose의 `${KTDM_DOCKER_NETWORK_MODE:-host}` 및 resolved `host` network를 같이 유지한다.
  API는 loopback BFF가 요구하는 `ktc.cli api --host 0.0.0.0 --port 12601`, UI는
   두 모드 모두 이미지에 `server.js`가 있는지 본다. 있으면 `exec node server.js`로 띄운다. 없으면(옛 이미지)
   기본 `build`는 `npm run build && exec npm run start`, `prebuilt`는
   `npm run start -- -H 0.0.0.0 -p 12605`로 띄운다. 어느 쪽이든 `12605` port다. 셸이 인증 값을 먼저 확인하는 것은 `build`뿐이고, `prebuilt`는
   Manager가 재생성 전에 같은 값을 확인한다.
- API와 UI의 `KTC_ADMIN_PROXY_SECRET`은 단 하나의 Manager root source
  `KOR_TRAVEL_CONCIERGE_UI_ADMIN_PROXY_SECRET`를 같이 사용한다.
- UI credential source는 Manager root `.env`의 `KOR_TRAVEL_CONCIERGE_UI_*`와
  `KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY`뿐이다. backend key는
  `KOR_TRAVEL_CONCIERGE_API_KEYS` comma-list의 exact member여야 한다. browser에 필요한 지도 키는 전용
  `KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY`로 분리하고 UI 컨테이너 **실행 env** `KTC_VWORLD_BROWSER_KEY`로
  넘긴다(Concierge T-212, 2026-11-26). UI 서버가 요청 때 읽어 로그인한 관리자 화면에 내려주므로 build 입력이
  아니다. 키 교체는 root `.env` 값을 바꾼 뒤 `activate-concierge`로 Concierge 네 runtime을 다시 만드는 것이다(재빌드
  불필요, 재생성 범위는 아래대로 넷 전체 — `docker restart`로는 새 env가 들어가지 않는다. `build` 모드는 시작 때
  `next build`를 다시 하므로 느리다). 값은 영숫자·`-`·`_`만 받고 `your_..._here` 자리표시자는 거부한다 — Concierge가
  "키 없음"으로 볼 값을 재생성 전에 막는다. 옛 이름 `NEXT_PUBLIC_VWORLD_SERVICE_KEY`는 `next build`가 번들에 박는
  이름이라 `prebuilt` 이미지에 효과가 없었고(2026-11-18~25 지도 "키 없음"), C6c 정확 allowlist가 이제 그 이름을 거부한다.
  **Manager와 Concierge UI 이미지는 짝으로 움직인다**: 이 Manager(새 이름)에 T-212 이전 UI 이미지를 `prebuilt`로 쓰면
  build 때 박힌 키로 동작하지만, `build` 모드로 쓰면 컨테이너 안 재빌드가 옛 이름을 찾아 지도가 "키 없음"이 된다. 반대로
  옛 Manager에 T-212 이후 이미지를 쓰면 두 모드 모두 "키 없음"이다. 되돌릴 때는 둘을 함께 되돌린다(또는 Manager는 두고
  옛 이미지를 `prebuilt`로만).
- Map과 geo의 관리 화면에서 저장한 외부 API 키의 암호화 키도 root `.env`에 앱마다 하나씩 둔다.
  - `KOR_TRAVEL_MAP_CREDENTIAL_ENCRYPTION_KEY`: Map API와 Dagster code-server만 같은 값을 받는다. 바꾸면 두 컨테이너를 함께 다시 만든다.
  - `KOR_TRAVEL_GEO_CREDENTIAL_ENCRYPTION_KEY`: geo API만 `KTG_CREDENTIAL_ENCRYPTION_KEY`로 받는다. 이 줄은 Manager compose로 geo를
    띄울 때만 쓰인다. odroid의 geo는 서버 고유 compose에서 돌므로 그쪽 `kor-travel-geo-api`에 `KTG_CREDENTIAL_ENCRYPTION_KEY`를 직접 넣는다.
  - 둘 다 선택 값이다. 없어도 compose와 기동은 멈추지 않고 키 저장만 503으로 거절된다. 교체는 `.env.example`을 따른다.
  - **외부 API 키 암호화 키 만들기**: 그 서버에서 `KEY`만 바꿔 돌린다. 값은 화면과 명령줄에 나오지 않고 형식이 맞는지만 알린다. 이미 값이 있으면
    그대로 둔다.

    ```bash
    sudo KEY=KOR_TRAVEL_MAP_CREDENTIAL_ENCRYPTION_KEY sh -ec 'umask 077
      exec 9>>/run/lock/kor-travel-docker-manager/global-mutation.lock; flock -n 9 || { echo "다른 변경이 진행 중이다" >&2; exit 1; }
      f=/opt/kor-travel-docker-manager/.env; get() { sed -n "s/^$KEY=//p" "$f" | tail -n 1; }
      if [ -n "$(get)" ]; then echo "$KEY: 이미 값이 있어 그대로 둔다"; else
        cp -p "$f" "$f.bak-credkey-$(date +%Y%m%dT%H%M%S)"; grep -v "^$KEY=" "$f" > "$f.tmp"
        printf "%s=%s\n" "$KEY" "$(openssl rand -base64 32 | tr "+/" "-_")" >> "$f.tmp"; cat "$f.tmp" > "$f"; rm -f "$f.tmp"; fi
      if get | grep -Eqx "[A-Za-z0-9_-]{43}="; then echo "$KEY: 형식 맞음"; else echo "$KEY: 형식 틀림(교체 중인 쉼표 목록이면 정상)" >&2; exit 1; fi'
    ```

    값을 새로 넣으면 고치기 전 `.env`의 사본이 같은 폴더에 남는다. 이 사본에도 다른 비밀값이 들어 있다. 앱이 새 값으로 떠서 키 저장이 되는 것을 확인하면 지운다:
    `sudo sh -c 'rm -f /opt/kor-travel-docker-manager/.env.bak-credkey-*'`
- provider 키 DB 저장 암호화 key(Concierge `KTC_CREDENTIAL_ENCRYPTION_KEY`, Common `secrets`)의 정본도 root `.env`
  하나다: `KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY`. compose가 API·MCP·Dagster code-server 셋에 같은 값을 넘기고
  (alembic one-shot은 API 서비스로 `docker compose run`하므로 같은 값), concierge 저장소 `.env`의 같은 이름을 덮는다 —
  concierge `.env`에는 두지 않는다. `${…:?}` 필수 값이라 비었거나 없으면 compose 해석이 멈춘다(빈 값으로 조용히 덮어
  설정 쓰기 503·저장 키 읽기 실패가 되지 않게). compose는 파일 전체를 보간하므로 키가 없으면 concierge만이 아니라 이 compose를
  쓰는 모든 작업(Map·PinVi·Dagster ensure·재생성, C6c 검증, `activate-*`)이 compose 해석 단계에서 멈춘다. **이 Manager를 올리기 전에** 키를 만들어 넣는다(생성·교체 절차는
  `.env.example` 해당 절). 값을 바꾼 뒤에는 `activate-concierge`로 재생성하고, 옛 key 제거 전에 `ktcctl
  provider-keys rotate`를 마치고 `ktcctl provider-keys rotate --check`가 통과하는지 본다(Common AC-16).
  떠 있는 concierge가 #372 이전 판이면 `ktcctl rotate-provider-keys`를 쓴다.
- API의 `KOR_TRAVEL_CONCIERGE_APP_ENV=production` 및
  `KOR_TRAVEL_CONCIERGE_API_AUTH_ENABLED=true`도 root authority다. 둘 중 하나가 local/false이면 C6c 검증이
  API가 unauthenticated default로 내려가는 것을 막기 위해 재생성 전에 중단한다.

`docker-compose.override.yml`는 쓰지 않는다. trusted installer가 고정하는 `/opt/kor-travel-docker-manager`는
canonical execution root이며, home checkout은 Compose file·cwd·env-file source가 될 수 없다. 옛 legacy override는
2026-08-26 1회성 `compose-boundary stage-legacy-override`/`retire-legacy-override`로 root `.env`에 이관을 마쳤고
두 명령은 2026-11-02에 지웠다. 그때 남은 owner-only archive(C6c state 아래 `legacy-compose-override/`)는 restore
대상이 아니다.

Concierge 재생성(배포 뒤·운영 rollback의 이미지 교체 뒤)의 공식 경로는 아래 하나다.

```bash
sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl \
  compose-boundary activate-concierge --confirm
```

- root 실행만 허용하고 project root·lock 경로는 고정이다(caller가 바꿀 수 없다). mode는 `production` 또는 n150의
  exact `rehearsal/rebuildable`(PinVi production·Map principal 필수 contract 포함)만 받는다 — deployment mode를
  수동으로 `production`으로 바꾸지 않는다.
- host 변경 lock(3.z의 G)으로 `rebuild-pinned`·pin 회전·M05·installer와 직렬화한다(ADR-51 C-2). 다른 변경이 G를
  쥐고 있으면 기다리지 않고 `cannot acquire the Manager mutation lock: ...`으로 종료 코드 2를 낸다.
- canonical `/opt` Compose에서 Concierge API/MCP/Dagster code server/UI와 그 전이 `depends_on` 서비스, 실제로 참조한
  top-level secret/network/volume/config만 추린 root-owned 일시 projection을 만들어 출력 없이 raw/resolved C6c
  경계까지 검증한다. 같은 projection으로 정확한 네 service만 `--no-deps --force-recreate --no-build`한다 — 무관한
  Map/PinVi candidate의 미준비 credential guard가 Concierge 경로를 막거나 runtime 입력으로 섞이지 않고, 이미지가
  없으면 운영 source 디렉터리에서 조용히 빌드하지 않는다. projection은 매번 만들고 즉시 지운다.
- 이미지는 root `.env`의 `KOR_TRAVEL_CONCIERGE_{API,MCP,DAGSTER,UI}_IMAGE`가 정한다. rollback은 이 넷을 직전
  이미지로 바꾼 뒤 같은 명령을 실행한다(Concierge `docs/dagster-adoption.md` "장애와 rollback").

이미 Dockerfile 정상 빌드가 끝난 UI는 root `.env`에
`KOR_TRAVEL_CONCIERGE_UI_START_MODE=prebuilt`를 명시하고
`KOR_TRAVEL_CONCIERGE_UI_IMAGE=sha256:<64자리 이미지 ID>`로 선택한다. 기본값은 `build`이며 빈 값·오타·그 외 값은 거부한다.
공식 projection이 정본의 기존 명령을 확인한 뒤 고정된 `prebuilt` 시작 명령을 렌더링한다.
C6c는 raw/resolved 양쪽의 모드별 명령·기존 root 인증/allowlist·loopback/host 경계를 그대로 검사한다.
재생성 전 같은 G 아래에서 선택한 실제 이미지 ID와 OCI source
`https://github.com/digitie/kor-travel-concierge.git`, 40자리 소문자 revision,
정상 이미지 기본 `Cmd`가 `["node","server.js"]`나 `["npm","run","start"]`인지, `WorkingDir=/app`인지 확인한다.
태그·일반 Node 이미지·다른 명령/workdir/entrypoint override는 거부한다.
이 metadata 검사는 `.next` 빌드 성공이나 browser용 공개 입력의 일치를 증명하지 않으므로,
운영자는 선택 revision의 정상 빌드·BUILD_ID·공개 입력·native 부품 검증을 먼저 마쳐야 한다.
시작 시 재컴파일하지 않아 공개 build 입력(`NEXT_PUBLIC_API_BASE_URL`)을 바꾸려면 정상 이미지를 새로 빌드해야 한다.
지도 키는 build 입력이 아니어서(위 UI credential 항목) 두 모드 모두 실행 env로 들어간다.
API/MCP/Dagster 이미지 선택은 그대로 유지할 수 있지만 재생성 범위는 여전히 네 runtime 전체다.
별도 override·UI 단독 적용·자동 이미지 생성/retag는 없고, `build`로 되돌리면 기존 시작 동작을 쓴다.
이 옵션을 사용하려면 해당 SDK 소스가 포함된 trusted Manager를 먼저 설치한다.

### 7.1 실행 파일만 담은 웹 이미지로 바꾸는 순서

앱이 웹 이미지에서 개발 도구를 빼면 `next`와 `npm run start`를 쓸 수 없다. 시작 명령이 두 이미지를 모두 받게 된 뒤에만 이미지를 바꾼다.

| 앱 | 시작 명령이 있는 곳 | 이미지를 바꾸기 전에 할 일 |
|---|---|---|
| Concierge, PinVi | Manager의 `docker-compose.yml` | 새 Manager 설치 |
| Weather | 운영 호스트에 따로 둔 Compose | 아래 patch 적용 |
| Transport의 웹 네 개(공개 웹 포함) | Transport 저장소의 Compose와 그 배포 사본 | 네 웹의 Compose를 모두 새 명령으로 바꾸기(Transport 배포 문서). 공개 웹은 `docker-compose.shared.yml`의 `frontend`다 |
| Map, Geo | 이미지의 기본 명령 | 없음 |

Transport의 core 배포(`apply-core-candidate`)는 backend, code-server와 함께 공개 웹도 바꾼다. 그래서 core를 배포하기 전에 운영 폴더의
`docker-compose.shared.yml`부터 새것으로 바꾼다. 실행 파일만 담은 이미지(transport #467 이후)를 옛 Compose로 띄우면 공개 웹이 재시작을 되풀이한다.
그 전 이미지는 옛 Compose로도 뜬다. 운영 폴더에서 `grep -c server.js docker-compose.shared.yml`이 1 이상이면 새 Compose다.

Weather는 Manager를 설치한 뒤 `deploy/web-start/odroid-host-compose.weather.patch`를 [ui-password.md §3.1](ui-password.md#31-weather-odroid)과 같은
방법으로 적용한다(백업, `--dry-run`, 적용). 백업 이름은 `compose.yml.before-web-start`로 한다. #760의 patch를 이미 적용했으면 그것을 `patch -R`로 먼저 뺀다.
옛 patch는 `git show 23b23dc0:deploy/web-start/odroid-host-compose.weather.patch`로 얻는다. 그 다음 옛 이미지 그대로 다시 만들어 새 명령부터 확인한다.

```bash
k service-release resolve weather --group main --only kor-travel-weather-web --json
k service-release recreate weather --group main --only kor-travel-weather-web --confirm --wait-timeout 180 --json
docker inspect -f '{{.State.Status}} {{.RestartCount}} {{json .Config.Cmd}}' kor-travel-weather-web-latest   # running 0 ["sh","-ec",…]
```

`k`는 [ui-password.md](ui-password.md)에서와 같다. `--dry-run`이 어긋나면 `compose.yml`이 바뀐 것이니 멈추고 patch를 다시 만든다.
`resolve`가 막히면 `compose.yml.before-web-start`로 되돌린다. 로그인 화면까지 확인한 뒤에 새 이미지를 배포한다.

**새 이미지를 올린 뒤에는 두 번 본다.** 배포가 끝난 직후와 5분 뒤에 아래를 돌리고 로그인 화면을 연다. 두 번 모두 `healthy`이고
`RestartCount`와 시작 시각이 같아야 한다. Concierge 재생성은 `healthy`를 기다리지 않으므로 이 확인이 전부다.

```bash
docker inspect -f '{{.State.Health.Status}} {{.RestartCount}} {{.State.StartedAt}}' kor-travel-weather-web-latest   # odroid
docker inspect -f '{{.State.Health.Status}} {{.RestartCount}} {{.State.StartedAt}}' kor-travel-concierge-ui-latest       # n150
```

`service-release`는 컨테이너를 바꾼 뒤 처음 본 것과 current를 발행하기 직전의 것을 견준다. 그 사이(적어도 15초) 다시 시작했으면 발행하지 않는다.
15초보다 긴 간격으로 죽는 컨테이너는 놓칠 수 있다. 5분 뒤 확인은 그것을 잡으려는 것이다.

**되돌릴 때는 거꾸로 한다.** 앱 이미지를 먼저 옛 이미지로 되돌리고, 그 다음에 Compose나 Manager를 되돌린다. 순서를 바꾸면 옛 명령이 줄인
이미지에서 `next`를 찾지 못해 컨테이너가 재시작을 되풀이한다.

**웹이 재시작을 되풀이하거나 unhealthy이면 먼저 멈춘다.** 떠 있는 채로는 `recreate --only`도 거부될 수 있다. 멈춘 웹 하나는 받는다.

| 상태 | 순서 |
|---|---|
| 이미지는 그대로이고 Compose만 바꿨다 | `docker stop kor-travel-weather-web-latest` → `compose.yml.before-web-start`로 되돌리기 → 위의 `recreate --only` |
| 새 이미지 배포가 실패했다(실행 이미지가 current와 다르다) | `docker stop` 뒤에도 `recreate`와 `apply-core-candidate`가 거부된다. [ui-password.md §5.1](ui-password.md#51-재생성이-막힐-때)의 `compose-args` 명령으로 웹 하나만 current의 이미지로 다시 만든다 |

두 번째 경우 `apply-core-candidate`가 API와 코드 서버까지 바꾼 뒤 실패했을 수 있다. 코드 서버는 상태가 컨테이너 안에 있으므로 이 명령으로 다시 만들지 않는다.
웹만 되돌리면 `verify`는 나머지 둘의 차이를 계속 보고하고 다음 배포도 막힌다. 웹이 `healthy`가 되면
[배포 실패 기록](service-current-release.md#실패후속-수용-경계)대로 schema와 상태를 확인하고 고친 이미지를 낼지 정한다.

Concierge는 수동 `docker compose`·일반 `ensure`로 대체하지 않는다. 성공 뒤 실제 공개 브라우저에서 Concierge 로그인→BFF 동작→로그아웃을 검증한다. 이 재생성은 기본 runtime인 Dagster code server를 사용한다(옛 APScheduler `legacy-scheduler` profile은 2026-11-02에 지웠다). backend 전환은 먼저 기존 실행자를 중지·drain하고 Concierge의 `docs/dagster-adoption.md`에 있는 generation CLI로 수행한다.

## 8. pinned runtime 배포 (ADR-51 마이그레이션 전진)

pinned 재구축은 기존 중지된 daemon을 보존하고 webserver와 필요한 code location을 확인한다.
실행 중·재시작 중·미설치 daemon은 기존 경로다. 명시적 dagster-plane converge는 기존대로
시작/복구한다. 의도적 중지와 비정상 종료를 구별하지 않으며, 중지된 daemon의 이미지·설정
갱신은 명시적 수렴까지 미룬다. daemon OFF 동안 자동 스케줄·자동 복구는 제공되지 않는다.
기존 host mutation lock 밖의 직접 Docker 변경을 영구 차단하지 않는다.


> 현재 배포 protocol은 이전 compatible-pair, cache-target, standalone DB backup mutation과 Map UI 회전의
> **공개 CLI 운영 경로**를 모두 퇴역시켰다. 과거 v1–v4 manifest와 v5–v8 rebuild journal·tombstone은 실행
> 근거가 아니며, 아래 비운영 `rebuild-pinned`만 generation을 배포하는 정본이다. 파기형 v8 journal·resume
> 설계의 근거는 `docs/decisions.md` ADR-51과 `docs/journal.md`에 남아 있다.

이 절의 managed mutation은 `rebuild-pinned` 하나와, 그 안의 공용 Dagster plane 수렴만 따로 도는
`dagster-plane converge`(§8.2 — generation·pin을 바꾸지 않고 같은 G 아래에서 plane daemon·webserver만 다시 만든다) 둘이다.

빌드가 금지된 운영 호스트에는 WSL에서 만든 pair 후보 이미지를 먼저 옮긴다.
`scripts/run-pinned-rebuild-once <Manager SHA> <새 결과 경로> --prebuilt-only`는 Map API·Dagster
이미지 태그가 빠졌거나 Compose 후보 이미지의 입력이 현재 설정과 다를 때 런타임 교체와
DB 마이그레이션 전에 종료한다. 준비된 이미지가 일치하면 기존 소스 검증과 배포를 진행한다.

### 8.1 비운영 pinned runtime 배포

실제 운영 환경에는 이 절을 적용하지 않는다. typed 환경 pair
`KTDM_DEPLOYMENT_ENVIRONMENT=rehearsal` 및 `KTDM_DEPLOYMENT_LIFECYCLE=rebuildable`를 frozen canonical
environment에서 함께 명시한 비운영 환경만 다음 command를 실행할 수 있다. `local/development`,
`rehearsal/rebuildable`, `production/operational` 외 조합과 production 환경에 flag만 추가한 조합은 모두
mutation 전에 거부한다.

```bash
# 일반 배포: DB를 보존하고 head까지 전진한다. 같은 pair면 수렴만 한다.
sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl \
  pinvi-pair rebuild-pinned --confirm
# 유일한 파기 경로: Map application·Map Dagster·PinVi DB를 지우고 빈 DB에서 다시 만든다.
sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl \
  pinvi-pair rebuild-pinned --restart --reason "<한 줄 사유>" --confirm
# 복원 등으로 DB identity가 비파괴로 바뀌었을 때: 지금 떠 있는 DB를 새 기준으로 받아들인다.
sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl \
  pinvi-pair rebuild-pinned --adopt-live-databases --reason "<한 줄 사유>" --confirm
```

이 command는 추적된 exact Map·PinVi commit만 Git archive build source로 쓰며 `.env` checkout HEAD,
old image, old manifest를 candidate authority로 쓰지 않는다. source는
`<state_root>/pinned-runtime-sources/<role>-<revision>/tree`다 — 없을 때만 canonical HTTPS에서 그 revision을
얕게 받아 `git archive`로 풀고(ADR-51 E-3), 있으면 git 없이 그대로 쓴다. `.env`의 `KOR_TRAVEL_MAP_REPO_DIR`·
`PINVI_REPO_DIR` checkout은 재구축·M05의 입력이 아니다(readiness 화면과 비핀 compose 기본값만 쓴다).

순서는 다음과 같다.

1. **admission** — root, host-global mutation lock(G) 하나 안에서 runtime pin registry
   snapshot을 읽는다(ADR-51 C-3부터 pinned rebuild lease는 없다). 조건 없는 차단·낡은
   execution 결박은 결과의 `warnings`에만 남고, 대기 중인 pair 회전 intent만 거부한다.
2. **candidate** — exact source를 materialize하고(이번 pair가 쓰지 않는 옛 source는 지운다), Map builder
   image(pinset tag, 이미 있으면
   재사용)와 Manager가 build하는 Map UI·PinVi image의 ID를 attest한다. 뒤의 네 image는 후보 태그가 있고 그 image의
   build 입력 label이 지금 frozen render의 `build` 절 digest와 같을 때만 재사용하고, 다른 서비스만 하나씩 다시
   빌드한다(빌드 뒤에도 다르면 배포하지 않고 멈춘다). 세 schema head(Map application·Map
   Dagster·PinVi)는 candidate image에서 관측한다. 여기까지는 DB를 건드리지 않는다.
3. **판정** — 두 PostgreSQL을 frozen Compose에 맞춰 기동한 뒤 state root의 `deploy-status.json`과
   비교한다. `committed`이고 같은 pair·같은 image·같은 DB identity·같은 head면 빌드·migration·정지 없이
   떠 있어야 할 것만 맞추고 끝난다(`outcome: converged`). 지난 배포가 본 DB identity와 지금 DB가 다르면
   아무것도 바꾸기 전에 거부한다 — `--adopt-live-databases` 또는 `--restart`로만 넘어간다.
   DB 버전이 후보 이미지의 마이그레이션 기록에 없으면(옛 이미지로 되돌리는데 DB가 이미 앞선 경우)
   이때도 멈추기 전에 거부한다. 그 버전을 담은 이미지로 배포해야 한다. 이 검사는 두 앱의 API 이미지에 직접 물으므로
   이미지에 `/usr/local/bin/python`, 작업 폴더의 `alembic.ini`, `alembic` 패키지가 있어야 한다. 하나라도 없으면 DB 버전이
   head와 다를 때 배포가 거부된다(이때도 아무것도 멈추지 않는다).
4. **전진** — `deploy-status.json`을 `in_progress`로 쓰고 runtime과 one-shot writer를 멈춘다.
   `--restart`면 여기서 세 DB를 지운다. 없는 DB만 만들고, Map application schema one-shot·Dagster storage
   migration·PinVi admin bootstrap을 멱등으로 돌린 뒤 각 head를 Manager가 DB에서 직접 읽어 candidate
   head와 대조한다. PinVi C6c canonical smoke와 전 서비스 readiness·image·secret isolation을 확인하면
   `deploy-status.json`을 `committed`로 바꾼다(`outcome: deployed`). 커밋이 남기는 기록은 이 파일
   하나다 — v6 manifest는 ADR-51 D-2부터 쓰지 않는다.
5. **실패** — runtime과 one-shot writer를 멈추고 남은 PinVi bootstrap credential을 정리한 뒤 원래 오류를
   낸다. DB는 자동으로 지우지 않는다. 상태는 `in_progress`로 남고 다음 실행이 처음부터 다시 돈다 —
   모든 단계가 다시 돌려도 안전하다. **이때 Map과 PinVi는 멈춘 채다.** 오류를 고치고 같은 `rebuild-pinned --confirm`을 다시
   돌려야 살아난다. Docker 오류나 시간 초과였으면 그대로 다시 돌린다.

`deploy-status.json`이 없는 호스트는 기준선 없는 전체 경로를 한 번 돈다. state root에 남은 v6
manifest·v8 journal·legacy tombstone은 넘겨받지도 고치지도 않는다(ADR-51 B3). 결과 JSON은
launcher·`chain17`이 읽는 `success`·`phase`(항상 `committed`)·`pinset_sha256`·`schema_heads` 키를 유지한다.

v6 manifest(`pinned-runtime-generation-v6.json`)는 ADR-51 D-1부터 이 Manager의 어떤 reader도 읽지
않고, D-2부터는 커밋도 쓰지 않는다 — M05 driver는 committed `deploy-status.json`을 대조하고
`in_progress`면 거부한다(실패한 배포 뒤에는 한 번 commit될 때까지 M05가 멈춘다). 배포 상태를 사람이
보려면 `sudo -n cat <state_root>/deploy-status.json`이나 rebuild `result.json`을 읽는다 — 공개 view·
`pin publish-generation`은 없어졌다. `.env`의 `KTDM_PINNED_RUNTIME_PUBLIC_ROOT`는 더 아무 의미가
없다(남아 있어도 무해). source/ETL 재적재는 committed 뒤 별도 workflow다.

호스트에 남은 아래 파일은 아무것도 읽지도 쓰지도 않는다. 지우는 것은 **선택**이며, D-1 이전 Manager로
되돌릴 일이 더는 없다고 판단한 뒤에만 한다(그 release의 M05 driver는 private v6 파일을 읽는다 —
`runtime-pin-registry.md` §1-2). 두어도 판정은 바뀌지 않는다.

- `<state_root>/pinned-runtime-generation-v6.json` (private)
- `/var/lib/kor-travel-docker-manager-public/pinned-runtime-generation-v6.json` (공개)
- `/var/lib/kor-travel-docker-manager-public/pinned-runtime-rebuild-v8.json` (공개)
- private `pinned-runtime-rebuild-v8-*.json`, `legacy-tombstone-v8-*.json`, v2–v7 artifact

`/var/lib/kor-travel-docker-manager-public` 디렉터리 자체는 지우지 않는다 — runtime-pins·
runtime-executions 공개 사본이 그 안에 있다.

ADR-51 E-3부터는 `<state_root>/pinned-runtime-sources-v5/`(pinset별 bare 저장소와 봉인 worktree)도 아무것도
읽지도 쓰지도 않는다. 지우는 것은 **선택**이며, E-3 이전 Manager로 되돌릴 일이 없다고 판단한 뒤에만 한다 —
그 release는 이 봉인 트리를 오프라인으로 재검증하고, `.env`의 두 checkout(정규 절대 경로, 비root 소유,
origin이 canonical HTTPS)을 source 동의 증거로 읽는다.

ADR-51 D-3부터는 `<state_root>/map-application-300-artifacts/`(pinset별 Dagster storage permit 마운트
원천)와 `<state_root>/map-application-300-candidate/`(pinset별 영수증 디렉터리)도 아무것도 읽지도 쓰지도
않는다. 지우는 것은 역시 **선택**이며, D-3 설치 검증(재구축·M05)이 끝나고 D-3 이전 Manager와 M1 이전
Map pinset의 조합으로 되돌릴 일이 없다고 판단한 뒤에만 한다 — 그 조합의 storage one-shot은 pinset별
`permit.json`을 읽는데, Manager는 그것을 다시 발급하지 않는다.

### 8.2 공용 Dagster plane만 수렴 (`ktdctl dagster-plane converge`)

> **NH-4 포함 release(옛 별칭 `workspace.yaml` 제거, 2026-10-17) 설치 전 선행 단계.** n150 공용 daemon·webserver가 아직
> 옛 별칭 `config/dagster-shared/workspace.yaml`을 붙이고 있으면, 별칭이 없는 release로 symlink가 넘어간 뒤 다음
> 재시작에서 마운트가 깨진다. 그래서 **현재 release로 먼저** `ktdctl dagster-plane converge --dry-run`으로 차이를 보고
> `--confirm`으로 plane을
> `workspace.<KTDM_HOST>.yaml` bind로 다시 만든 뒤 설치한다(`docker inspect`로 두 컨테이너의
> `/opt/dagster/dagster_home/workspace.yaml` 마운트 source 이름 확인). 설치기는 flip 전에 같은 것을 본다(`plane-binds`) —
> 떠 있는 plane이 새 release에 없는 workspace 파일을 붙이고 있으면 "converge 먼저"로 거부한다.

**언제 쓰나.** 공용 workspace(`config/dagster-shared/workspace.<host>.yaml`)나 그 digest env를 바꾸는 Manager release를
설치한 **직후**, pinned 재구축 전에 preflight가 공용 daemon·webserver를 unhealthy로 보고할 때다. 떠 있는 두 컨테이너는
옛 release의 workspace bind와 옛 `KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST`로 만들어졌으므로, location이 빠지면(예: #476의
weather·transport) healthcheck가 사라진 code-server를 기다려 unhealthy로 남는다. 재구축 안의 plane 수렴이 이것을 고치지만
preflight는 plane이 unhealthy이면 재구축을 시작하지 않는다 — 이 명령은 그 수렴 한 조각만 따로 돈다. n150은
`rehearsal/rebuildable`이라 일반 `ensure dagster`는 거부된다(`_validate_mutation_environment`).

**순서(n150).** ① Manager 설치 → ② `dagster-plane converge --dry-run`으로 서비스별 차이를 본다 → ③ `--confirm` 전에
호스트 preflight(`~/preflight.sh`, 저장소 밖)의 **plane health를 뺀 나머지 검사**(load·디스크·상시 서비스 등)가 PASS여야
한다. 그 순간 실패해도 되는 항목은 **plane health 하나뿐**이고(이 명령이 고치는 대상이다), 운영자·소유자가 그것을
받아들이고 `--confirm`을 돌린다 — 일반 면제가 아니다. 다른 항목이 하나라도 실패하면 돌리지 않는다 → ④ `--confirm` → ⑤ preflight가 **전부** PASS → ⑥ pinned 재구축. `--dry-run` 이유에 `rendered image is not present
locally`가 있으면 아래 "host 이미지 운반"을 먼저 한다 — `--confirm`은 빌드하지 않고 거부한다(ADR-67, 2026-11-24 전에는 G 아래에서
n150이 15분 남짓 빌드했다). `--dry-run` 결과의 `images`가 전부 `ready`여야 `--confirm`이 재생성까지 간다.

**host 이미지 운반(ADR-67).** 운영 박스(n150·odroid)는 이미지를 빌드하지 않는다. Windows 개발 장비의 WSL에서, 설치할 Manager
revision의 체크아웃으로:

```bash
# 개발 장비(WSL) — build context 내용 해시가 compose 태그와 같아야 빌드한다. 운영 박스에서는 거부한다.
python3 scripts/dagster_host_image.py build --builder kt-multiarch --platform linux/amd64 --output-dir ~/ktdm-dagster-host-dist   # n150
python3 scripts/dagster_host_image.py build --builder kt-multiarch --platform linux/arm64 --output-dir ~/ktdm-dagster-host-dist   # odroid(qemu binfmt:
#   docker run --privileged --rm tonistiigi/binfmt:qemu-v9.2.2 --install arm64 — WSL 재시작마다)
# 개발 장비 → 운영 박스: tar sha256을 receipt와 대조 → ssh docker load → 받은 쪽 platform·내용 label·layer digest 대조.
python3 scripts/dagster_host_image.py load --ssh <host> ~/ktdm-dagster-host-dist/kor-travel-dagster-host_<tag>_<arch>.tar
```

`load`는 이미지만 넣는다(컨테이너·compose는 건드리지 않는다). 스크립트 없이 하려면 `ssh <host> docker load < <tar>` 뒤
`docker image inspect --format '{{.Architecture}} {{index .Config.Labels "io.kor-travel-docker-manager.dagster-host-content"}}' kor-travel-dagster-host:<tag>`가
호스트 arch와 태그를 내야 한다.

순서는 **⓪ 이미지 운반 → ① Manager 설치 → ② `--dry-run`(`images`가 전부 `ready`) → ③~⑥**이다. 운반을 설치보다 먼저 한다 —
설치 뒤 운반 전에 pinned 재구축이 돌면 plane 재생성 단계에 닿기 **전에**(아무것도 멈추기 전) 같은 사유로 거부된다(`_require_shared_plane_images_ready`).
odroid도 같다(arm64 tar, odroid는 Codex 몫). odroid가 `ensure dagster`로 plane을 올리는 경우에도 빌드하지 않는다 — tar를 받은 뒤
`ensure dagster`(`--build` 없이)이고, 그 경로는 arch만 보고(T-MGR-05 preflight) 내용 label은 보지 않는다.

```bash
# 보기만 한다(아무것도 바꾸지 않고 종료 코드는 항상 0). 서비스별 차이(이미지·env 이름·파일 digest 떠 있는 값 != render 값)와 health(한 번 관측)를 낸다.
sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl dagster-plane converge --dry-run
# 다른 plane 서비스만 다시 만들고 두 컨테이너가 healthy가 될 때까지 기다린다(상한은 render healthcheck에서 파생).
sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl dagster-plane converge --confirm
```

- **같은 조건**: pinned 재구축의 lock·환경 계약 그대로다 — host 변경 lock G를 잡은 뒤(다른 변경이 쥐고 있으면 기다리지 않고
  종료 코드 2) trusted root `.env`를 frozen snapshot으로 읽고 `rehearsal/rebuildable`·PinVi production·Map principal 필수를
  확인한다. 대기 중인 pair 회전이 있거나 launcher가 물려준 lock 아래면 거부한다. `local`·`production` 호스트는 이 명령이
  아니라 `ensure dagster`가 정본이다.
- **범위**: plane 서비스는 설치된 release의 render에서 모양으로 파생한다(`installed_shared_dagster_plane`). 재구축과 같은
  `up -d --no-deps <webserver> <daemon>` 하나만 부른다 — Map·PinVi slot 서비스, gateway, code-server는 건드리지 않는다.
  plane이 실을 location의 옛 Dagster 서비스가 돌면(이중 발화) 거부한다.
- **render 폐포(호스트별)**: Map·PinVi가 사는 호스트(n150)는 재구축과 같은 pinned 폐포로 frozen render를 잡는다(#632).
  Map·PinVi가 없는 호스트(odroid)는 전체 문서로 잡는다(#632 전과 같은 길) — pinned 폐포의 뿌리(Map·PinVi slot·one-shot·Concierge)는
  odroid에 소유자가 없어 dry-run까지 `scoped compose dependency has no local owner`로 거부됐다(2026-11-28). 어느 쪽이든 plane
  `run`/`up`은 호스트 소유 검사(`_assert_host_mutation_scope`)를 지나므로 이 호스트 소유가 아닌 서비스는 바꾸지 못한다.
  odroid도 lock·환경 계약은 같다(root `.env`가 `rehearsal/rebuildable`이라 `ensure dagster`는 거부된다).
- **판정**: 두 컨테이너가 render와 같으면(이미지 ID·env 전부·command·entrypoint, 재구축의 `_shared_plane_current`)
  다시 만들지 않는다. `--confirm`은 재생성했든 안 했든 두 컨테이너가 healthy인지 본다 — 상한은 render healthcheck의
  `start_period + (interval + timeout) × retries + 15초`(가장 긴 서비스, 60~900초; 지금 daemon은 465초 — probe는 앞 probe가
  끝난 뒤 interval을 쉬고, 디스크 대기 중에는 probe 하나가 timeout까지 걸린다)이다. healthy면 `outcome: current`/`recreated`
  (종료 코드 0), 아니면 `current_not_healthy`/`recreated_not_healthy`·종료 코드 2와 서비스별 health를 낸다(healthcheck가
  없는 컨테이너는 기다리지 않고 바로 실패). daemon의 healthcheck는 workspace의 code-server 전부가 SERVING인지도 보므로 남은
  location의 code-server가 내려가 있으면 그것을 먼저 고친다.
- **`--dry-run`**: 결과는 `would_recreate`(다시 만들 것이 있다)·`current`·`current_not_healthy` 가운데 하나이고 어느 것이든
  health를 한 번 보고(기다리지 않음) 싣는다. 보기만 하므로 **종료 코드는 항상 0**이다 — 판정은 운영자가 한다.
- **출력**: 결과에는 늘 `health`와 `remaining_drift`(재생성 뒤 남은 차이, 재생성하지 않았으면 `{}`)가 있다. `--json`은 secret-free 결과를 낸다 — env 값은 healthcheck가 이름으로 대조하는 파일 digest
  env(16진 16자)만 싣고 나머지는 이름만 싣는다.

## 9. 두 번째 호스트 odroid (ADR-58 accepted)

이 절은 ADR-58의 운영 절차다. **T-MGR-01a~05(01a·01a-F·01b·01c·02·02r·03·03r·04·04r·05)는 전부 머지·n150 설치 완료**다
(`docs/tasks-done.md`) — §9.1-8 이후·§9.2 이후를 막던 게이트는 풀렸다. odroid Manager 설치(2026-10-17 NH-6 #524)와
geo·weather·transport의 `host: odroid` 전환(registry, 2026-10-14~15)도 이미 반영됐다. **아직 남은 것은 T-MGR-06**
(host 플립 PR ×3 — transport → weather → geo의 공개 HAProxy backend 전환과 그 파생물 전체를 정식 PR로 닫는 것, 선행
조건은 `docs/tasks.md` T-MGR-06)뿐이다. 호스트 규칙(포트 동일·호스트만 `.13`)은 `ports.md`, 배치표·실측은
`platform-topology.md` §10. 각 단계는 ssh timeout 밖(tmux/nohup)에서 돌린다. n150 변경 전에는 n150 `~/preflight.sh` PASS가 선행한다.

### 9.1 odroid 초기화 — 상태(2026-10-13)와 남은 순서

**완료(소유자, 2026-10-13 03:4xZ)**: WSL에서 `ssh digitie@192.168.1.13` 직접 키 로그인(종전 "No route"는 WSL Docker 잔재 네트워크가
`.13`을 가린 것 — 제거됨); `/etc/sudoers.d/digitie` NOPASSWD:ALL(`sudo -n` 동작); `digitie` docker 그룹 추가; `timedatectl set-ntp true`
+ timesyncd 재시작으로 시계 동기(2026-10-13 03:38Z, RTC 갱신; 상주 서비스 유지). 비root 선행 실측(arch·RAM·디스크·cgroup·Docker·
시계·상주 서비스·포트·DHCP·방화벽 부재)도 끝났다.

**미완 — 순서대로**(효과 검사는 §9.5; 전부 root):

0. **n150에서 먼저(odroid 불필요)**: geo cs `db_backup`·`mv_refresh` 중 `memory.stat anon` 최대값 + PG cgroup anon, weather hot set
   (`pg_buffercache`), weather 매시 run 소요 p95(location 상한 2 vs 1), transport run 소요, geo `mv_refresh` 소요 → geo 플립 조건·
   `dagster.yaml` 상한의 근거.
1. **NTP 영속화(모든 설치 단계에 선행 — 시계가 틀리면 apt·pip·`docker pull`·TLS가 전부 실패한다)**: timesyncd는 enabled이지만
   이번 부팅에서 start job이 없었다(`ConditionTimestamp` 빈 값 — 보존 unit `webvnc-router-timesyncd-config.service`와의 ordering cycle,
   가정 강함). ⓪ `journalctl -b | grep -iE 'ordering cycle|timesyncd'`로 확정 → ① 보존 unit을 고치지 않고 drop-in 하나
   (`/etc/systemd/system/webvnc-router-timesyncd-config.service.d/override.conf`: `[Unit]` `DefaultDependencies=no`
   `After=local-fs.target` `Before=systemd-timesyncd.service`) + `daemon-reload`(NTP 서버 `pool.ntp.org`는 그 패키지 소유 — 바꾸지
   않는다) → ② `hwclock --systohc` → ③ **재부팅 2회 재검증**(매번 `ConditionTimestamp` 채워짐 ∧ `synchronized: yes` ∧
   `/var/lib/systemd/timesync/clock` mtime 갱신 ∧ 오차 < 1 s; 전지 판정은 `hwclock -r`로만 — `date`는 epoch 때문에 2017이 안 나온다).
   ⓪~③ 실패가 중단선(§14-16). 선택지는 §14-25. **④ `After=time-sync.target` drop-in은 여기서 넣지 않는다** — Manager 설치 뒤
   **11**에서(`ktdm-backend.service`가 그때 생기고, docker drop-in은 사이클 미해소 상태에서 넣으면 콜드 부팅마다 Docker(**Plex 포함**)·
   Manager 영구 미기동이라 재부팅 2회 PASS가 선행해야 한다).
2. **잔여 envelope(root)**: `nvme smart-log`, `fio randread/randwrite 4k QD32`·`seq 1M`을 NVMe 위에서(`/mnt/media/kor-travel/`
   트리는 4에서 만든다 — 4를 먼저 하거나 `/mnt/media` 아래 임시 디렉터리에서 재고 지운다) Plex 유휴·재생 중 2회, `sysbench cpu`, `ss -ltnp`/`ss -lunp`(8080/1994·UDP 6개 소유), `docker volume inspect media`, `du -sh /var/lib/docker`,
   `findmnt -no SOURCE /mnt/media`(9의 `KTDM_DATA_SOURCE_DEVICE` 값 — 파티션 유무는 미실측), `nmcli … con show webvnc-router-ethernet` +
   `webvncrouter.network_setup`이 `ipv4.method`를 덮는지, `testparm -s`·`net usershare info --long`(우리 경로가 어떤 SMB 공유 아래에도
   없음), `docker info`. 결과는 `platform-topology.md` §10.2 갱신.
3. **SSH 마무리 — 시계와 무관하니 0 다음 바로 해도 되고, 그쪽을 권한다**(NOPASSWD:ALL이 이미 설치돼 LAN에서 비밀번호 로그인이
   곧 무비밀번호 root인 창이 열려 있다 — ADR-58 "닫힌 것"의 반쪽 상태): Windows `ssh.exe`·n150 공개키 추가 등록 →
   `PasswordAuthentication no` + `sshd -t` + 새 세션으로 키 로그인 확인 **뒤** 기존 세션 종료(§14-5 전제). docker 그룹은 이미 추가돼
   있다(Manager는 root systemd로 돈다 — 사람의 `docker ps`도 된다).
4. **디스크(B안, §14-22)**: NVMe에 트리 `/mnt/media/kor-travel/{shared-data/pgdata, geo-data/{rustfs,source}, weather-data/prometheus,
   preserved, swapfile}`(root:root 0755) → n150과 같은 경로 `/home/digitie/kor-travel-{shared,geo,weather}-data`를 **fstab bind 마운트**
   (`none bind,x-systemd.requires=/mnt/media`; symlink는 대안 — `/home/digitie`가 Samba `[homes]` 공유라 symlink는 지워질 수 있다)
   → `daemon.json`(없음 → 신규)에 로그 회전 `max-size 20m`·`max-file 3`(eMMC 수명) → **swapfile 4 GB**(`dd`, 0600, `mkswap`, fstab,
   `vm.swappiness=10`). 게이트: `df /var/lib/docker` free ≥ 18 G(실측 33 G PASS), `/mnt/media` free ≥ 330 G(실측 555 G PASS; 우리
   트리 ≈150~230 G 추정 + 여유). A안(data-root를 NVMe로 이전)은 Plex·webvnc 중단과 `media` volume 모양 확인이 선행 — 대안.
5. **compose v2·buildx 설치 + cgroup/memswap 효과(swap 켠 뒤)**: §14-26에 따라 Ubuntu `docker-compose-v2`(2.40.3) + `docker-buildx`
   (0.30.1)(추천 — 엔진 교체 없음, Plex 무접촉) 또는 docker.com `docker-compose-plugin` 5.x. 효과: `docker compose version` v2 이상 ∧
   **Manager compose가 `docker compose config`로 렌더됨** ∧ `docker buildx version`; major를 기록하고 n150(5.2.0)과 다르면 Manager
   렌더 테스트를 두 major로 돌린다. `docker info`에 `No memory limit support`·`No swap limit support` **문자열 부재**(WARNING 개수가
   아니다 — cgroup v1 deprecation WARNING은 거짓 빨강). cgroup 효과(양방향): `docker run --rm --memory 64m --memory-swap 64m
   python:3.12-slim python -c "b=bytearray(128*2**20)"` → exit 137 ∧ `OOMKilled`; `--memory 64m` 단독 → **통과**(swap 사용 — memswap
   정책이 필요한 이유); `--memory 256m --memory-swap 256m` → exit 0; limit 파일은 v1 `memory.limit_in_bytes`(v2면 `memory.max`) 양쪽
   수용. **swap accounting 켜짐**(T-MGR-03 memswap 규칙의 전제): cgroup v1 `/sys/fs/cgroup/memory/memory.memsw.limit_in_bytes`
   존재(v2면 컨테이너 cgroup의 `memory.swap.max`) ∧ `--memory 64m --memory-swap 64m` 컨테이너의 그 파일 값 == `memory.limit_in_bytes`
   — 파일이 없으면 `memswap_limit`가 조용히 무시되고 limit 초과가 OOM이 아니라 swap이 된다. 실패 = 중단선.
6. **폐기(parking-radar·Portainer만)**: ① 전 컨테이너 `docker inspect`(특히 Plex)·`docker volume inspect media`를
   `/mnt/media/kor-travel/preserved/`에 저장 ② Portainer stack export(같은 곳 — `/home/digitie`에 Plex·Portainer compose가 없어 Plex
   정의는 Portainer 볼륨 안일 개연성) ③ 저장한 inspect로 Plex 재생성 dry-run ④ 그 뒤에만 Portainer 컨테이너 stop·rm(**볼륨 유지,
   `volume prune` 금지**) ⑤ parking-radar만 `compose down` + 그 이미지만 `rmi`(`image prune -a` 금지 — Plex 이미지) ⑥ HAProxy `pr2`
   제거. Plex·Samba·webvnc-router·8080·1994·UDP 리스너는 건드리지 않는다.
   **`media` named volume 주의**: 이 volume은 `/mnt/media` **전체**를 bind한다(2026-10-17 실측 — 지금은 쓰는 컨테이너 없음). 어떤
   컨테이너에 붙이면 `/mnt/media/kor-travel`(PG·geo·weather 데이터)과 `/mnt/media/ktdm`(Manager release·state)까지 그 컨테이너에
   보이고 쓰인다. 다시 쓸 때는 필요한 하위 디렉터리만 bind하는 volume으로 바꾼다. `volume rm`·prune으로 지우지도 않는다.
7. **방화벽(추천 (가) — §14-28 소유자 결정; (나)면 보존 서비스 TCP+UDP 허용 행 필수, `ports.md`)**: root `nft list ruleset`·`iptables-save` 기록 → `table inet ktm`만 적용(`flush ruleset` 금지) →
   `nftables.service` enable(docker.service보다 먼저) → n150·제3 LAN 호스트에서 `nc -z` 매트릭스(열림·닫힘 둘 다) + 보존 효과
   (재부팅 전후 TCP+UDP listen 집합 동일 ∧ Plex 자동 검색 ∧ `nc -zu` 137/1900) + `iptables -t nat -S DOCKER` 존재 — **재부팅 뒤 한 번 더**.
8. **Manager 설치**(전제 = 5의 compose·buildx): 호스트 래퍼 스크립트 사본(§14-30 — 추천: n150 홈의 `~/preflight.sh`·
   `~/guarded-rb.sh`와 같은 모델로 odroid 홈에 사본; 설치 자체는 래퍼가 아니라 §3 블록(2026-12-12 정정); `preflight.sh`는 n150 특유 검사를 §9.5의 odroid 효과 검사로 바꾼다; ADR-58 결정 10)
   → root clone → 현지 root 소유 wheelhouse 발행(§3.1, aarch64) → `scripts/install-ktdm-trusted-release --expected-source-revision <sha>`
   → `ktdm-backend` systemd(`MemoryMax=300M`; `After=time-sync.target` drop-in은 11에서) → `/health`. **frontend(대시보드 `12905`)는
   §14-29 결정 전 설치하지 않는다**(추천 (가) backend만). 형제 체크아웃 `/home/digitie/kor-travel-geo`·`…/kor-travel-weather`·
   `/home/digitie/apps/kor-travel-transport`.
9. **root `.env`(odroid)**: `KTDM_HOST=odroid`, PG 튜닝·이미지(`KTDM_POSTGRES_IMAGE=imresamu/postgis:16-3.5` 등), workspace digest
   (`sha256sum config/dagster-shared/workspace.odroid.yaml | cut -c1-16`), `KTDM_DATA_SOURCE_DEVICE=<2의 `findmnt -no SOURCE /mnt/media`
   실측값 — 예: `/dev/nvme0n1p1`; 틀리면 T-MGR-05 프리플라이트가 매 `ensure`를 거부한다>` — 설정하면 **올릴 서비스의 쓰기 bind
   전부**가 그 장치여야 하므로 그 서비스의 데이터 경로 env를 NVMe 아래로 둔다: `KOR_TRAVEL_SHARED_PGDATA`·`RUSTFS_DATA_DIR`·`PROMETHEUS_DATA_DIR`·`GRAFANA_DATA_DIR`·`KOR_TRAVEL_GEO_BACKUP_DIR`(compose의 쓰기 bind 소스
   전부; 읽기 전용 설정 bind는 보지 않는다), 호스트별 `KTDM_PROD_URL_*`(`_DAGSTER`는 odroid
   plane host), `KOR_TRAVEL_DAGSTER_UI_PASSWORD`, geo/weather/transport 비밀 — `scp`로 0600/root(비밀번호 SSH 단계에서는 보내지 않는다)
   → `ktdctl targets validate`.
10. **arch 실측**: `docker info --format '{{.Architecture}}'`=aarch64, `docker image inspect … .Architecture`=arm64, dagster-host는 WSL에서 arm64로 빌드해
    `scripts/dagster_host_image.py load --ssh`로 받는다(ADR-67 — odroid에서 빌드하지 않는다; `pip check`는 빌드가 한다), `imresamu/postgis` 안 `pg_isready` 경로 존재, base digest가 manifest list인지(`buildx imagetools inspect`),
    `postgis_full_version()` major.minor == n150.
11. **NTP ⑤ — 부팅 순서 결박(1의 재부팅 2회 PASS 뒤에만, Manager 설치 뒤)**: `systemd-time-wait-sync.service` enable +
    `docker.service`·`ktdm-backend.service` drop-in `After=time-sync.target` → 재부팅 1회 → 컨테이너 전부 Up ∧ Manager `/health` ∧
    `ConditionTimestamp` 채워짐(§9.5 NTP 항목). 사이클이 되살아나면(Docker·Plex·Manager 미기동) drop-in을 걷고 1로 돌아간다 — 중단선.

### 9.2 호스트 플립 PR 배포 절차(target마다 1회 — transport → weather → geo)

**전체 순서(0~11).** 이 표의 번호가 이 저장소에서 "순서 N"의 정본이다(§5·§9.4·§9.6·`tasks.md` T-OPS가 가리킨다). target당 반복하는
세부 절차는 아래 "target당 절차 ①~⑥".

| 순서 | 단계 | 게이트 |
|---|---|---|
| 0 | n150 `~/preflight.sh` PASS; Manager 로컬 체크아웃을 origin/main 최신으로(§14-9) | |
| 1 | T-MGR-01a~d·02~05 머지(tenant target host 전부 n150) → n150 재설치 → `ensure dagster`(instance digest 1회 → plane·코드서버 재생성, tick 공백 ≈2 min) → `ensure map`(geo 간선 삭제·geo bind 1줄 반영) | n150 `compose config` 변경이 **ADR-58 결정 1의 허용 diff 목록 ①~⑨** 안(테스트가 diff를 계산한다); `targets validate`; `ensure map`·`ensure pinvi` 성공 |
| 2 | odroid 초기화 §9.1 0~11 전부(8 이후는 1 뒤에만 — Manager 설치 포함) | §9.5 NTP·cgroup·디스크·compose·`nc` 매트릭스·arch 항목 |
| 3 | odroid `ensure dagster`(**PG 포함**, imresamu; plane은 빈 workspace) → `ensure storage` → `ensure cadv`. 이 단계에서 생기는 role/DB는 **`dagster_shared`뿐**(db-init-dagster가 `dagster` target의 service); geo·weather role/DB는 각 플립의 `ensure geo`(8b)·`ensure weather`(6b)가 그 target의 db-init으로 만든다(`shared-postgres-onboarding.md` §11 "누가 올리나") | `pg_isready`·`postgis_full_version()`; plane healthy, workspace `load_from: []`; `\du`에 `kor_travel_dagster_shared_app` |
| 4a | **transport 플립 PR** → target당 절차 ① | n150 plane healthy(5 location) |
| 4a′ | odroid **transport role/DB one-shot**: 설치 루트에서 `docker compose run --rm --no-deps kor-travel-shared-db-init-transport`(`docker-compose.yml:588` — 어느 target의 service도 등록된 `init_steps`도 아니라 `ensure`가 돌리지 않는다, ADR-58 결정 3) | `\l`에 `kor_travel_transport`·`\du`에 `kor_travel_transport_app`; `kor_travel_transport_dagster` **없음** |
| 4b | target당 절차 ②(transport: 그 저장소의 배포 스크립트 → migrate → 참조 로드) | odroid `sudo -n ktdctl targets validate --json` → `targets.transport.host == odroid`(배포 스크립트가 읽는 값, `docker-management.md` §3.2); odroid plane healthy(1); 5분 스냅샷 1회; 같은 시각 run 두 호스트 0건 |
| 5 | target당 절차 ③·④(n150 `ensure map` cs 재생성; transport `.env.prod` allow-list += n150; HAProxy `pr`/`pr-api`/`transport*` → `.13`) | n150 transport backend **stop 상태**에서 Map export 1회 성공 |
| 6a | **weather 플립 PR** → ① | n150 plane healthy(4) |
| 6b | ②(`ensure weather` → migrate → 적재 재개) | odroid plane healthy(2); 첫 run; 동시 run 0건 |
| 7 | ③·④(n150 `ensure pinvi` ETL cs + pinvi-api 재생성; HAProxy weather/weather-api → `.13`) | n150 weather-api **stop 상태**에서 PinVi ETL 1 run + trip view weather card 비어 있지 않음 + odroid access log peer `.14` |
| 8a | (ADR-58 결정 13의 geo 플립 조건 통과 시) **geo 플립 PR** → ① | n150 plane healthy(3) |
| 8b | ②·⑤(소스 반입 → `ensure geo`(db-init-geo가 role·DB·**확장 4종** `x_extension` 생성 — T-MGR-03) → full load → `mv_refresh` → 키 정책) | `kor_travel_geo`에서 `\dx`에 postgis·pg_trgm·unaccent·pg_stat_statements(스키마 `x_extension`); odroid plane healthy(3); `/v2/reverse` smoke; full load run cancel 없이 SUCCESS; `mv_refresh` 소요 < 태그 상한의 70 % |
| 9 | (`mv_refresh` 다음 날, geo 야간 창 밖) ③·④(n150 `ensure map` cs·API 재생성, `.env` geo API key, concierge 설정, Map UI BFF 경로 §14-10; HAProxy geo/geo-api → `.13`; Track 1 재계획 수용) | n150 geo-api **stop 상태**에서 Map geocode e2e(키 경로 200); Track 1 센서 계획 1건 생성 |
| 10 | ⑥(n150 `ensure prom` 재생성 — 타깃·federate는 플립 PR 파생물) | `count(up{host="odroid"})==N` ∧ 전부 1; 시계 rule 0 firing |
| 11 | §9.6 해체 | n150 `ensure map`·`ensure pinvi` 성공 ∧ n150에 geo/weather/transport 컨테이너 0개 |

반대 순서(odroid 먼저)는 이중 수집이라 쓰지 않는다. 각 단계는 ssh timeout 밖(tmux/nohup).

**target당 절차 ①~⑥.** PR은 registry `host:` + 파생물 4종(`workspace.n150.yaml`에서 빠짐·`workspace.odroid.yaml`에 들어감, compose
consumer env 기본값, `config/prometheus/prometheus.yml`)만 바꾼다(`dagster.yaml` 불변). 적용:

1. n150의 그 code-server **stop**(이중 수집 금지 — 공백 시작) → n150 Manager 재설치(§3) → n150 plane 재생성
   `ktdctl dagster-plane converge --dry-run` → `--confirm`(workspace digest 기본값 변경으로 daemon·webserver 재생성, tick 공백 ≈2 min;
   코드서버는 재생성되지 않는다; 운영 호스트에서 `ensure dagster`는 거부되고 공용 PG까지 담긴 target이라 쓰지 않는다) → n150 plane
   healthy(location 수 −1).
2. odroid root `.env`의 `KTDM_DAGSTER_WORKSPACE_DIGEST`를 새 `workspace.odroid.yaml`의 sha256[:16]으로 **먼저** 갱신(설치기가 flip
   전에 대조한다) → odroid에 **같은 sha** 재설치 → `ktdctl targets validate`(설치된 workspace 파일 sha256[:16] == digest env를
   효과로 검사) → odroid plane 재생성(`ktdctl dagster-plane converge --dry-run` → `--confirm`) → odroid `ensure <target>`(transport는 그 저장소의 배포 스크립트 —
   계획명 `deploy-prod.sh --host 192.168.1.13`, transport ADR-014/T-TRN-01이 오늘의 `deploy-server14.sh`를 대체할 **예정**이며 아직 없다;
   weather/geo는 `ensure weather`/`ensure geo` → migrate → 적재 재개) → odroid plane healthy(location 수 +1), 첫 run
   SUCCESS, **같은 시각 run이 두 호스트에 0건**.
3. consumer 전환: n150 `ensure map`(transport·geo 플립 뒤 — cs·API 재생성)·`ensure pinvi`(weather 플립 뒤 — ETL cs + pinvi-api
   재생성). `.env` 편집이 아니라 compose 기본값(커밋 파생물)이 바뀐 결과다. root `.env`에 옛 loopback 재정의가 남아 있으면
   `targets validate`가 거부한다. transport는 `.env.prod`의 export allow-list에 n150을 더한다; geo는 공개 키 정책(§14-21)을 적용하고
   Map `.env` 키·concierge 설정을 맞춘다.
4. HAProxy backend를 `.13`으로(§9.4) — n150 쪽 컨테이너가 stop인 상태에서 Map geocode/transport export/PinVi ETL 1 run + PinVi trip
   view weather card가 비어 있지 않음을 확인한 뒤.
5. geo만: 소스 ZIP 반입(파일 수 > 0 프리플라이트) → serving DB 직접 full load(하루 창, LONG_JOBS 24 h) → `mv_refresh` → 키 정책 →
   consumer 전환은 **다음 날** geo 야간 job 창 밖(Track 1 전량 재지오코딩 수용, ADR-58 "관계"). geo 플립 조건의 정본은 ADR-58
   결정 13(anon 산식 ≤ 7.5 − 여유 − 6.35·swapfile·cgroup 효과·백업/drill off·weather 7일 정상 상태) — 통과하지 못하면 geo는 n150에
   남긴다.
6. 마지막: n150 Prometheus 타깃·federate는 플립 PR에 이미 들어 있다 → `ensure prom` 재생성 → `count(up{host="odroid"})==N` ∧ 전부 1,
   시계 rule 0 firing.

### 9.3 장애 시 재배포(롤백 아님)

odroid 서비스 깨짐: 같은 sha 재`ensure`. DB 깨짐: drop → 재적재(geo 재적재 뒤에는 `public_api_keys`가 비므로 키 정책을 다시
적용한다). n150 공용 PG로 되돌리는 경로는 설계하지 않는다. consumer 전환 단계는 실패 시 "n150 Manager 옛 sha 재설치 + n150 cs 재start"가
가능한 상태를 §9.6 해체 전까지 유지한다.

### 9.4 HAProxy backend 전환표(OPNsense, 저장소 밖)

| 공개 host | 전 | 후 | 시점(§9.2 전체 순서) |
|---|---|---|---|
| `pr.` / `pr-api.` | `.14:14002` / `14001` | `.13:14002` / `14001` | 5 |
| `transport.` / `transport-api.` | `.14:12305` / `12301` | `.13:12305` / `12301` | 5 |
| `pr2.` | odroid legacy `3000` | **제거** | §9.1-6 폐기 |
| `weather.` / `weather-api.` | `.14:12205` / `14101` | `.13:12205` / `14101` | 7 |
| `geo.` / `geo-api.` | `.14:12505` / `12501` | `.13:12505` / `12501` | 9 |
| odroid plane 공개 host(§14-4) | ADR-54 redirect | `.13:11001` | 3 |
| `dagster.` | `.14:11001` | 불변 | — |
| `manager.` / `manager-api.` | `.14:12905` / `12901` | 불변(n150 Manager) — odroid Manager용 host는 §14-29 (나)일 때만 2행 추가 | — |

XFF: weather web `WEATHER_UI_TRUST_PROXY=true`는 HAProxy의 XFF strip+append 전제 — 불변. transport export는 peer IP
allow-list라 `.14`를 더하면 된다.

### 9.5 검증 체크리스트(효과 기반)

- [ ] NTP: 재부팅 2회마다 timesyncd `ConditionTimestamp` 비어 있지 않음 ∧ synchronized yes ∧ clock 파일 mtime 갱신 ∧ 오차 < 1 s; UDP 123
      차단 재부팅에서 컨테이너 0개·Manager 미기동 → 해제 뒤 기동(§9.1-11 효과)
- [ ] cgroup·swap: 64m+swap64m → 137·OOMKilled, 64m 단독 → 통과, 256m → 0; `swapon --show`에 `/mnt/media/kor-travel/swapfile` 4 G;
      운영 중 cs·PG cgroup의 `memory.memsw.max_usage_in_bytes` == `memory.max_usage_in_bytes`(swap 0 효과)
- [ ] 디스크: PGDATA·rustfs·source bind가 **NVMe 장치**(`findmnt -T … -o SOURCE`; 매 `ensure` 프리플라이트가 `KTDM_DATA_SOURCE_DEVICE`와
      대조), eMMC free ≥ 18 G, NVMe free ≥ 330 G, Plex `docker ps` Up + 저장된 inspect로 재생성 dry-run 성공, Plex 라이브러리가
      `/mnt/media/kor-travel`을 스캔하지 않음
- [ ] compose: `docker compose version` major 기록, Manager compose `docker compose config` 렌더 성공, `docker buildx version`
- [ ] `nc -z` 매트릭스(재부팅 전후): 11000/11002/12503/14106/14005/12101 LAN에서 닫힘; 12501/14101/14001 n150·HAProxy 열림·제3 호스트 닫힘;
      12901/14103/14104/12103 n150만; 12905는 §14-29 (가)면 리스너 없음·(나)면 n150·운영자만; 22 키만(비밀번호 로그인 거부); 보존 서비스 listen 집합 동일 + Plex 자동
      검색 + `iptables -t nat -S DOCKER` 존재
- [ ] 주소: DHCP 임대 갱신 뒤에도 `.13` 유지(§14-20 추천 안 OPNsense 예약 기준 — static을 택하면 `nmcli … con show`의 `ipv4.method manual` 확인으로 대체)
- [ ] SMB 노출 없음: `testparm -s`·`net usershare info --long`에 `/mnt/media/kor-travel`·`/home/digitie/kor-travel-*` 없음; digitie SMB
      세션에서 transport `.env.prod`·root `.env`가 읽히지 않음(root 0600)
- [ ] arch: `uname -m`·이미지 arch 일치·dagster-host arm64 tar 운반(`load --ssh`, ADR-67)
- [ ] n150 geo-api·transport backend·weather-api가 **stop인 상태에서** Map geocode·transport export·PinVi ETL 각 1 run 성공 + PinVi trip
      view weather card 비어 있지 않음; odroid access log peer `192.168.1.14`, odroid PG `pg_stat_activity` application_name; Map→geo
      **키 경로** 200(면제 아님)
- [ ] n150 공용 PG에 세 DB 연결 0 — drop 전, consumer 트래픽 있는 상태에서
- [ ] 두 plane 각 3 location; 같은 시각 run 두 호스트 0건; `count(up{host="odroid"})==N` ∧ 전부 1; federate된 `weather_*`; 시계 rule 0 firing
- [ ] 메모리: OOM-kill 0·swap < 1 GB를 geo mv_refresh·weather 3h/12h·transport Opinet이 각 ≥1회 포함된 창에서
- [ ] PG backend drill: odroid PG backend 하나 `kill -9` → 60 s 안에 세 `/health` 200·daemon healthy·code-server 3개 SERVING·다음 tick 정상
- [ ] odroid 전원 off drill: PinVi trip view p95 < 3 s, Map MOIS run이 budget의 10 % 안에 FAILURE, concierge 장소 확정 지연 < 3 s
      (consumer 쪽 connect timeout 분리는 각 저장소의 몫)
- [ ] geo: full load run cancel 없이 SUCCESS; mv_refresh 소요 < 태그 상한의 70 %
- [ ] 해체 뒤 n150 `ensure map`·`ensure pinvi` 성공, n150에 geo/weather/transport 컨테이너 0개; HAProxy 공개 host 전부 200

### 9.6 n150에서 해체(마지막 단계)

| 항목 | 조치 |
|---|---|
| 공용 PG `kor_travel_geo`/`kor_travel_weather`/`kor_travel_transport`/`kor_travel_transport_dagster` | `DROP DATABASE`(≈183 GB), 롤 drop, pg_hba `10.88.0.0/24` 잔재 제거 |
| geo/weather 스택, transport 두 compose project | Manager `stop` → **`docker compose rm -sf <geo/weather 서비스 목록…>`**(서비스 범위 명시 — bare `down`은 map/pinvi/PG까지 내린다), 이미지 정리; `../kor-travel-geo`·`../kor-travel-weather` 체크아웃 삭제 |
| n150 workspace의 3 location | 플립 PR 파생물이 이미 뺐다 |
| compose `map-api → geo-api` 간선 | T-MGR-01b에서 이미 삭제(R7) |
| cron `run-standalone-backup.sh transport` | odroid로 이동 — §14-7 소유자 결정 전 추천값(대안: 아무것도 안 함) |
| HAProxy n150 backend 8개 | §9.4 |
| 효과 | `ensure map`·`ensure pinvi` 성공, n150에 geo/weather/transport 컨테이너 0개, 공용 PG에 `kor_travel_geo` 없음 |

## 10. 일반 절차 — 호스트 추가와 target 이전(T-MGR-NH NH-7)

§9의 odroid 단계는 이 두 절차의 **사례**다. 호스트 이름·주소·target 이름은 인자이고, 코드는 바뀌지 않는다 — 바뀌는 것은
registry(`config/docker-targets.yml`)와 커밋된 파생물(테스트가 계산값과 대조한다)뿐이다. 설계와 남은 가정은 `docs/multi-host.md`.

**공통 수용 기준.** 이동 대상을 소유하지도 소비하지도 않는 호스트의 렌더는 byte 그대로다. 확인은 각 호스트의 설치 `.env`로
`docker compose config`를 PR 전후로 비교한다.

**0단계(두 절차 공통).** 바뀌는 호스트마다 `~/preflight.sh` PASS일 때만 시작한다. 재설치·적재·dump/restore처럼 긴 단계는 ssh 연결에
기대지 않게 tmux/nohup 안에서 돌린다(연결이 끊기면 compose 재생성 도중에 멈춘다).

### 10.1 호스트 추가 `<name> <addr>`

1. **registry PR.**
   - `hosts.<name>: {addr: <addr>}`를 더한다(IPv4 리터럴, `default`는 하나뿐).
   - 모든 target은 `host:`를 이미 명시한다(생략은 로더가 거부 — NH-1).
   - 그 호스트에 둘 infra를 정한다: 공용 plane·PG(`dagster`), RustFS(`storage`)의 목록에 `<name>`을 더한다. Dagster 합류 tenant나
     RustFS를 쓰는 서비스를 그 호스트에 둘 때만 더한다 — 빠지면 `targets validate`(NH-2)가 plane 규칙·`depends_on`으로 거부한다.
     `cadv`(`all`)는 자동이다.
   - 파생물은 테스트가 실패하며 내용을 알려 준다: `config/dagster-shared/workspace.<name>.yaml`, Prometheus 타깃
     (`config/prometheus/prometheus.yml`).
2. **호스트 준비(저장소 밖).** OS·Docker·compose v2·cgroup swap accounting·NTP·데이터 장치·방화벽. 효과 검사는 §9.1·§9.5가 사례다.
3. **Manager 설치(그 호스트).** root clone → 현지 wheelhouse → `scripts/install-ktdm-trusted-release`(§3). 설치 전 그 호스트 root
   `.env`에 다음을 둔다:
   - `KTDM_HOST=<name>`
   - `KTDM_DAGSTER_WORKSPACE_DIGEST`(`sha256sum config/dagster-shared/workspace.<name>.yaml | cut -c1-16`)
   - 호스트별 값: arm64면 `KTDM_POSTGRES_IMAGE`(digest 핀, major 16), `KTDM_PG_*`, `KTDM_*_MEM_LIMIT`, `KTDM_DATA_SOURCE_DEVICE`
     — `.env.example`의 "호스트별" 절

   이 값들은 **설치 전에** 둔다 — 설치기가 flip 전에 `targets validate`(자기 식별·소비자 origin·workspace digest·PG 이미지·교차
   호스트 간선)를 돌리고, digest가 새 release의 파일과 다르면 거부한다.
4. **infra 첫 기동(새 호스트만).** 목록에 넣은 것만: `ensure dagster`(그 호스트의 공용 PG·plane을 처음 세운다 — 이미 운영 중인 호스트의
   plane 재생성은 `dagster-plane converge`로 한다) → `ensure storage` → `ensure cadv`.

### 10.2 target 이전 `<target> <from> <to>`

**PR.** registry에서 그 target의 `host:` 한 줄(`<from>` → `<to>`)을 바꾼다. 실패하는 파생물 테스트가 고칠 파일을 이름으로 말한다:
- `workspace.<from>.yaml`·`workspace.<to>.yaml`(Dagster 합류 target)
- compose의 소비자 origin 기본값(`test_consumer_origin_defaults.py` — 소비자 서비스·env를 이름으로)
- `config/prometheus/prometheus.yml`
- `<from>`이 default 호스트면 compose의 `${KTDM_DAGSTER_WORKSPACE_DIGEST:-…}` 기본값(NH-4 결박 테스트)

`targets validate`가 같은 호스트에 있어야 하는 묶음을 강제한다. compose `depends_on` 간선이 그 근거다. 예를 들어 Map·PinVi·concierge는
함께 옮긴다(PinVi→Map·Map→concierge loopback, `docs/multi-host.md` §3.2).

**적용 순서.** 수동 단계가 섞여 있다. 그중 데이터 이동(④)과 HAProxy(⑥)는 **이 저장소의 범위 밖**이다. 상태가 있는 tenant(다시 만들 수
없는 DB — Map·PinVi·concierge)를 옮길 때는 ④~⑥ 전체가 **점검 시간 안**이다.

1. **`<from>`: 그 target의 code-server를 먼저 정지(수동)** — 두 plane이 같은 location을 동시에 돌리지 않게(이중 적재 방지).
   비-default 호스트면 그 호스트 root `.env`의 `KTDM_DAGSTER_WORKSPACE_DIGEST`를 **재설치 전에** 새 `workspace.<from>.yaml`의
   `sha256[:16]`으로 바꾼다(default 호스트는 compose 기본값이 파생물이라 `.env`에 두지 않는다). 그다음 `<from>`에 Manager를
   재설치하고(§3 — 설치기가 flip 전에 digest를 대조한다), plane을 다시 만든다:
   `ktdctl dagster-plane converge --dry-run` → `--confirm`(location 하나 줄어든 workspace). `ensure dagster`는 쓰지 않는다 —
   공용 PG까지 담긴 target이고 운영 호스트에서 거부된다.
2. **`<to>`: 같은 sha로 재설치.** 비-default 호스트면 같은 방식으로 `KTDM_DAGSTER_WORKSPACE_DIGEST`를 **재설치 전에** 새
   `workspace.<to>.yaml` 값으로 바꾼다. 재설치 뒤 `<to>`의 plane을 다시 만든다:
   `ktdctl dagster-plane converge --dry-run` → `--confirm`(location 하나 늘어난 workspace — code-server가 아직 없으면 plane은
   그 location을 기다리는 상태다). `targets validate`가 설치된 파일 == digest env를 효과로 검사한다.
3. **(상태가 없는 tenant는 4를 건너뛴다)** geo·weather·transport처럼 재적재가 정본인 tenant는 `<to>`의 fresh DB에 다시 적재한다
   (§9.2 ②의 사례) — 5로.
4. **`<from>`의 데이터 이동(수동, 범위 밖) — 쓰기를 멈춘 뒤에만.**
   1. 점검 시간을 잡는다.
   2. `<from>`에서 그 target과 그 소비자를 멈춘다: Manager `stop <target>`, 소비 target의 해당 서비스도 stop.
      **⑥이 끝날 때까지 정지 상태를 유지한다**(다시 켜면 옛 DB에 쓰기가 생겨 dump 뒤 변경이 사라진다).
   3. `<from>` 공용 PG에서 그 DB의 연결이 0인지 확인한다:
      `SELECT count(*) FROM pg_stat_activity WHERE datname = '<db>' AND pid <> pg_backend_pid();` → `0`.
   4. dump한다(`pg_dump -Fc`). **dump 파일은 정리(⑦)가 끝날 때까지 보존한다.** `pinvi`와 `transport`의 이 dump에는 내 차 연결의
      토큰도 들어 있다(⑥의 행 수를 맞추려고 빼지 않는다). 소유자만 읽게 두고 정리가 끝나면 지운다.
   5. `<to>` 공용 PG에 restore한다(role 리맵 — `shared-postgres-onboarding.md` §7).
   6. restore를 검증한다: 테이블별 행 수(또는 테이블 체크섬)를 `<from>`과 `<to>`에서 대조해 같아야 한다.
5. **`<to>`: `ensure <target>`**(db-init → migrate → 적재 재개). 확인: `<to>` plane healthy(location +1), 첫 run SUCCESS, **같은
   시각 run이 두 호스트에 0건**. 소비자가 있는 호스트에서는 소비자를 재생성한다(`ensure <소비자 target>` — compose 기본값이 바뀐
   결과이고 `.env` 편집이 아니다).
6. **HAProxy backend 변경(수동, 범위 밖).** 공개 host의 backend를 `<to>`의 addr로 바꾼다(§9.4 표가 사례). `<from>` 쪽이 멈춘
   상태에서 소비 경로 1회 성공을 확인한 뒤 바꾼다. 상태 있는 tenant의 점검 시간은 여기서 끝난다.
7. **`<from>` 정리(수동) — 되돌리기 경로를 정리 직전까지 남긴다(§9.3과 같은 원칙).** 정리 전 조건:
   - restore 검증(4.6)이 통과했다.
   - soak 기간 동안 `<to>`가 정상이다(그 target의 정상 run·소비 경로·오류율; 기간은 점검 계획에 적는다 — 하루 이상 권장).
   - dump 파일이 보존돼 있다.
   - `<from>` 그 DB의 연결이 0이다.

   그다음 `<from>`의 그 target 컨테이너를 project·디렉터리·서비스를 명시해 지운다:
   `docker compose -p <project> --project-directory <설치 root 또는 외부 project working_dir> -f <compose 파일> rm -sf <서비스…>`
   (bare `down` 금지 — 같은 project의 다른 target까지 내린다). 데이터를 옮긴 경우에만 `<from>` 공용 PG의 그 DB·role을 drop한다
   (§9.6이 사례). Prometheus 타깃은 PR 파생물이 이미 옮겼다.

되돌리기는 같은 절차를 `<to>` → `<from>`으로 다시 밟는 것이다(롤백이 아니라 재배포 — §9.3).


## Manager 웹·API 이전 후 CLI만 남기는 설치

**현재 n150 정책(2026-10-25)은 웹·API·CLI 모두 유지**다. 공식 일반 설치와 별도 frontend
갱신의 [실제 수용](reports/2026-10-25-manager-normal-update-acceptance.md)을 따른다.
아래 CLI 전용은 웹·API 이전을 별도 승인하고 완료한 호스트의 선택 경로이며,
현재 n150을 CLI 전용으로 전환하거나 서비스를 stop·disable하라는 지시가 아니다.

Manager 웹·API를 다른 호스트로 이전한 뒤 원래 호스트에서 정식 관리 CLI만 갱신할 때
trusted-release installer에 --cli-only를 사용한다. 먼저 운영자가 이전 완료를 확인하고
옛 ktdm-backend.service 및 ktdm-frontend.service를 stop·disable한다. 설치기는 대신
중지하지 않으며, lock 획득 직후와 정본 전환 직전에 두 서비스의 inactive/MainPID0을
요구한다. 전이 상태나 실행 중이면 거절한다.

기존 --expected-source-revision 및 --wheelhouse/SOURCE_CLONE 계약은 같다. root 소유
소스·오프라인 패키지·Compose·호스트 식별·plane bind 검사와 정본 symlink 전환은 유지한다.
--cli-only는 systemd/tmpfiles/logrotate 파일 설치와 daemon-reload/enable/start를 하지 않는다.
전환 후 정본 ktdctl targets validate --json로 CLI를 확인하며 실패하면 성공·오래된 release
정리를 하지 않는다. 복구에는 이번 검토한 CLI 지원 설치기를 root 소유로 보존해 사용한다.
보존한 설치기에 --expected-source-revision <이전 SHA> --cli-only <root 소유 clone>을
전달한다. 설치기 코드와 archive revision은 별개다. 옛 revision의 설치기를 다시 실행하면
--cli-only가 없거나 서비스를 시작할 수 있으므로 사용하지 않는다. 복구 후보도 기존 호스트
검증을 통과해야 한다. 과거 n150 CLI 전용 복구 검토는 당시 계획이며 현재 운영 모드가 아니다.

이는 CLI 설치만 변경한다. 별도 Dagster converge/rebuild 명령을 자동 실행하지 않으며
Dagster daemon OFF를 해제하지 않는다. 기본 설치 모드의 backend stop/start는 기존대로다.


## 호스트별 공용 instance 상한 보존

공식 값은 `config/docker-targets.yml`의 호스트 정책이다. 현재 n1506/Odroid5와 Odroid의 기존 Geo1·Weather3(2026-11-28 6·4로 올렸다가 같은 날 되돌림, ADR-69)·external_weather2·external_weather_slow1을 명시 정책으로 유지한다(로그 수준은 기본 INFO — 옛 WARNING 보존은 #634에서 걷었다). 기본 tag 목록의 다른 항목과 새 Concierge 안전 한도는 보존하며 `.env`에 별도 숫자·태그·로그 수준이나 독립 YAML path를 두지 않는다. 기존 tracked 기본 YAML은 수정하지 않는다. [구현·한계와 검증 상태](host-dagster-instance-config.md)를 먼저 확인한다.

정상 trusted installer는 새 release의 `.env` 복사 뒤, preflight와 alias 전환 전에 기존 G FD9로 `dagster-instance-config prepare --json`을 명시 호출한다. prepare는 파일 준비만 하고 공용 plane을 재시작하지 않는다. 기본 6은 원 파일을 사용하며 비기본 구성은 기존 root state 배치에 immutable 0444 파일을 생성한다. 잘못된 기존 파일은 덮어쓰지 않으며 원인을 고친 뒤 같은 공식 설치 절차를 다시 수행한다. 새 NVMe 마운트/부팅 의존성을 만들거나 OS 부팅을 막지 않는다.

운영 순서는 **Manager 설치 → `sudo -n ktdctl dagster-instance-config show --json`의 정확 네 필드 확인 → 기존 `targets validate --json` 및 plane 수렴 dry-run → 필요한 plane/code-server 공식 배포 → 실제 역할·UI 확인**이다. 새 Manager가 먼저 있어야 Transport PR139의 공식 caller가 show를 사용할 수 있다. caller의 자동 prepare·옛 tracked 파일 fallback은 금지한다. 반환된 전체 `sha256`으로 파일 정합을 확인하고, Compose의 instance digest는 앞 16자리로 유도한다. root state 부모가 0700이므로 일반 사용자 파일 직접 읽기 권한을 가정하지 않는다.

Manager 변경 기계는 기존 G와 frozen bind 재검증을 사용한다. 외부 deploy의 show 재확인과 Docker bind 전체가 같은 G 안에 있다고 보장하지 않는다. 특히 기본 6은 기존 `/opt` alias를 보존하므로 Manager 설치와 외부 배포를 겹치지 않게 조율한다. Odroid 내용 주소 파일도 host 정책을 임의 변경하는 통로가 아니다. 현재 5를 낮추는 튜닝, PG 변경, 실행 중 run 취소는 이 절차에 포함되지 않는다. 원문 env·자격정보·비밀이 포함된 Compose 출력은 기록하지 않는다.


## 11. 컨테이너 로그 상한 적용(ADR-61)

`docker-compose.yml`의 `x-logging`(`json-file`, 현재 `max-size` 50m × `max-file` 5)을 restart 정책이 `unless-stopped`인
서비스 전부(35개, 꺼진 profile 포함)가 받는다. one-shot은 받지 않는다. 로그 설정은 컨테이너를 **만들 때** 고정되므로
떠 있는 컨테이너는 다시 만들어질 때까지 상한이 없다. 다시 만들면 옛 컨테이너의 로그 파일도 함께 지워진다 — 조사에 필요한
로그는 그 전에 옮긴다.

**설치만으로 바뀌는 컨테이너는 없다.** trusted 설치는 compose `up`을 부르지 않는다. 설치 뒤 경로별로 일어나는 일(n150,
`KTDM_DEPLOYMENT_ENVIRONMENT=production`):

| 경로 | 다시 만드는 것 | 비고 |
|---|---|---|
| `rebuild-pinned`(새 pair) | Map·PinVi runtime 전부와 Valkey | runtime은 원래 다시 만드는 경로다. Valkey는 `up -d --no-deps --wait`(force 없음)라 평소엔 무연산인데 이번엔 config hash가 달라 한 번 다시 만든다 |
| `rebuild-pinned`(같은 pair 수렴) | **Valkey·Map API/UI/code-server·PinVi API/web/code-server를 한 번 다시 만든다** | `up -d --no-deps`라 compose가 config hash 차이로 다시 만든다. 평소의 무중단 수렴이 이번 한 번은 서비스별 짧은 재시작이다. code-server 재생성은 진행 중 run을 끊는다(preflight가 관련 run을 막는다). Valkey는 정상 종료 때 쓰는 RDB로 데이터를 유지한다 |
| `rebuild-pinned`·`dagster-plane converge`의 공용 Dagster plane | **공용 webserver·daemon을 한 번 다시 만든다**(2026-11-03 소유자 결정) | drift 판정(`_shared_plane_drift`)이 render의 `logging`과 컨테이너의 `HostConfig.LogConfig`도 대조한다(`logging options differ: max-file, max-size`). 다시 만드는 호출은 종전과 같은 `up -d --no-deps <webserver> <daemon>` 하나다. 재구축에서 daemon이 **멈춰 있으면** 멈춘 채 두는 종전 규칙대로 webserver만 다시 만든다(daemon은 다음에 그것을 켜는 경로에서). 다음 실행은 무연산이다. gateway는 이 경로 밖이다(아래) |
| `scripts/dagster-shared-cutover.sh <target> cutover|rollback` | 공용 daemon·webserver | 평범한 render로 `compose up -d --no-deps <daemon> <webserver>`를 부르므로 config hash 차이로 둘을 다시 만든다 — 다음 전환·되돌리기 창에 plane 재시작이 **부수 효과로** 따른다 |
| `ktdctl <target>` ensure | **production에서는 거부된다**(`ensure_target`: "production ensure is not permitted") | local 모드에서만 `up -d <services>`(`--no-deps` 없음)가 이름 붙은 서비스와 의존 중 config hash가 바뀐 것 전부를 다시 만든다 — 거기서는 `services`에 공용 PostgreSQL을 둔 target(geo·conc·map·pinvi·weather·dagster·`all`)이 공용 PostgreSQL까지 다시 만든다 |
| UI/API 컨테이너 설정 변경·reset(`update_container_config`·`reset_container_config`) | 그 서비스 하나(`up -d --force-recreate --no-deps`) | 이전부터 늘 다시 만들던 경로다(이 변경과 무관하게). production에서 허용된다. 공용 PostgreSQL에도 닿는다 — `CHECKPOINT`도 창 확인도 없으므로 **공용 PostgreSQL에는 쓰지 않는다** |
| `compose-boundary activate-concierge` | Concierge 네 서비스 | `--force-recreate`라 원래 다시 만든다 — 상한을 받는다 |

**설치 뒤 첫 재구축(또는 `dagster-plane converge --confirm`)의 plane 단계**: 공용 webserver와 daemon을 한 `up` 호출로
**함께** 다시 만든다(서로 의존하지 않아 compose가 동시에 다룬다 — UI와 스케줄러가 같은 시각에 내려간다). 둘 다
`stop_grace_period`가 없어 Docker 기본 10초 안에 멈추고, 새 컨테이너는 이미지·설정이 그대로라 곧바로 뜬다. 예상 중단은
**1~2분**(webserver: workspace를 다시 실을 때까지 Dagster UI·GraphQL 불가, healthcheck `start_interval` 5s; daemon: 그동안
스케줄·sensor·run queue dequeue·run monitoring이 멈춤, healthcheck `start_interval` 45s)이다. `converge`는 두 healthcheck가
healthy가 될 때까지 기다린다 — daemon이 `start_period` 90초 안에 healthy가 못 되면 다음 probe가 360초 뒤라 그 기다림은 약
7.5분까지 늘 수 있다(중단 자체가 길어지는 것은 아니다). 기다림의 상한은 render healthcheck에서 파생한 945초다(넘으면 재구축은
실패로 멈추고 converge는 종료 코드 2). 로그 설정 대조는 render가 말한 option만 본다 — Docker가 daemon 기본값에서 합쳐 넣은
option은 drift가 아니다(그래야 다시 만든 뒤 무연산이 된다). 컨테이너 로그 설정을 읽을 수 없으면 거부한다. **진행 중 run은 끊기지 않는다** —
run worker는 daemon이 아니라 각 code-server 컨테이너 안에서 돈다(`x-dagster-code-server-probe` 주석). 그 1~2분에 걸린 schedule
tick·queue는 daemon이 다시 뜬 뒤 처리되거나 밀릴 수 있다. n150 `~/preflight.sh rebuild`는 Map·PinVi location(`kortravelmap|pinvi`)의
STARTED/STARTING run이 있으면 시작을 막는다 — 같은 재구축이 Map·PinVi code-server를 다시 만들기 때문이다. Concierge run은 막지
않지만 plane 재생성은 그 run을 끊지 않는다. `dagster-plane converge`를 따로 돌릴 때도 같은 preflight(`rebuild`)를 먼저 돌린다.

**odroid**: odroid의 plane 컨테이너는 Manager project가 아니라 `kor-travel-odroid` project다. 거기서 `ktdctl dagster-plane
converge --dry-run`은 이제 daemon·webserver를 `would_recreate`(logging options differ)로 보고한다 — `--confirm`은 하지 않는다
(Manager project로 같은 container_name을 만들려다 이름 충돌로 실패한다). odroid plane은 그 host compose에 상한을 넣은 뒤 그
project로 다시 만든다.

**지금 추적된 경로가 없는 컨테이너**(install + 같은 pair 재구축 뒤에도 상한 없이 남는다): 공용 PostgreSQL, 공용 Dagster
gateway, rustfs, prometheus, grafana, cadvisor, 그리고 `activate-concierge`를 돌리기 전의 Concierge 넷(재구축이 daemon을
멈춘 채 둔 경우 daemon도). ADR-61의 "최대 250 MB"는 **다시 만들어진 뒤**의 상한이다. 각각의 경로는 `docs/tasks.md`(2026-11-03)가
추적한다:

- 공용 PostgreSQL: §6.1 C9(shared-postgres-onboarding)의 계획 창에서 따로 — 수동 `CHECKPOINT` 뒤 설치 root에서
  `docker compose -f docker-compose.yml up -d --no-deps kor-travel-shared-postgres`(`stop_grace_period` 300s, G 밖·C6c 밖의
  손 명령이라 창을 공지하고 한 번만). Manager 명령으로 이것을 하는 길은 없다.
- 공용 Dagster gateway: plane drift 경로(webserver·daemon) 밖이다 — 다음 cutover/rollback 창도 gateway는 부르지 않는다. 손
  명령(`up -d --no-deps kor-travel-dagster-gateway`, 상태 없는 nginx라 수 초) 또는 UI 재생성. 로그는 지금 4 KB다.
- rustfs·prometheus·grafana·cadvisor: Manager 경로 없음 — 손 명령(`up -d --no-deps <service>`) 또는 UI 재생성(rustfs는
  데이터 볼륨 유지, Prometheus·Grafana는 데이터 디렉터리 유지).

손 명령의 `--project-directory`·`--env-file`·`-f`에는 설치 root(`/opt/kor-travel-docker-manager`)의 전체 경로를 쓴다. 설치 root로 옮긴 뒤 상대
경로로 실행하면 compose가 release 실제 경로로 풀어 컨테이너를 그 release에 묶을 수 있다.

**odroid는 이 파일을 쓰지 않는다**(2026-11-03 읽기 전용 확인 — `kor-travel-docker-manager` project 컨테이너가 0개).
geo·weather·공용 PostgreSQL·공용 Dagster plane은 `kor-travel-odroid` project(`/opt/kor-travel-odroid/compose.yml`과
`/srv/ktdm-releases/*/images.yml` overlay)로 돈다. node-exporter·cadvisor는 실측상 아직 `kor-travel-odroid-monitoring`
project(`/opt/kor-travel-odroid/compose-mon.yml`)다 — registry `node` target은 T-OPS-01b 뒤의 좌표
(`kor-travel-host-monitoring`, `/opt/kor-travel-host-monitoring`)를 적고 있으니 그 이관과 함께 한다. transport는 transport
저장소의 compose(`docker-compose.yml`·`docker-compose.shared.yml`·`transport.override.yml`·admin compose, 실행 중 컨테이너의
label은 빌드 디렉터리 사본)로 돈다. odroid에 상한을 주려면 그 파일들(저장소 밖)과 transport 저장소에 같은 `logging` 정의를
넣어야 한다.


## 애플리케이션 의존성 exact 선언과 정상 설치 확인

Backend의 선택 애플리케이션 버전 정본은 `backend/pyproject.toml`이다. Poetry lock이
없는 현재 경로는 직접 사용 축과 Pydantic의 알려진 core 짝을 정확하게 선언하고,
공통 `--strict-python-application` 정책으로 검사한다. Manager에 없는 asyncpg·
psycopg·Alembic·Common Python을 검사 통과 목적으로 추가하지 않는다. 호스트 Dagster의
별도 daemon-pool 제약은 이 backend profile로 덮어쓰지 않는다.

정상 trusted installer는 기존처럼 새 release의 venv에서 offline wheelhouse로
의존성을 해석한다. 새 release와 같은 SHA 재사용 모두 표준 `pip check` 다음
`importlib.metadata`로 소스의 exact 선언과 실제 설치 버전을 대조한다. 새 release의
완료 표식과 root 전환은 검사 뒤다. graph가 정상이어도 버전이 오래됐으면 거부한다.
새 SDK 소스를 옛 venv에 `--no-deps`로 얹은 것을 새 애플리케이션 설치로 간주하지 않는다.

기존 wheelhouse를 덮어쓰지 않고 실제 대상 Python/ABI/아키텍처에 맞는 새 wheelhouse를
준비한다. 실제 merged Manager wheel의 metadata가 의존성 목록의 정본이다. 표준
`pip download --only-binary=:all:`과 기존
`scripts/provision-ktdm-offline-wheelhouse.py`를 사용하며, trusted Debian Poetry
build backend와 atomic publish 계약을 유지한다. x64 native wheel을 ARM으로 옮기거나
전역 pip upgrade·임의 overlay로 resolver 실패를 숨기지 않는다. normal installer는
새 경로를 `--wheelhouse`로 소비하고 누락·불일치는 root 전환 전에 실패한다.

실제 적용은 정확 CI·검토·병합 및 해당 호스트의 기존 SDK 작업 terminal/원상 복원
뒤 별도다. 기존 실행 root나 진행 중 SDK 스코프를 이 소스 변경에서 갱신하지 않는다.
설치 후 실제 source·PID·health·모듈 바이트와 선택 버전을 읽고 최소 인증 계약을
확인한다. frontend bytes가 같으면 기존 source/build/PID를 사실대로 재사용한다.

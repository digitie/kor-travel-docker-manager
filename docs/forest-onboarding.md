# kor-travel-forest 등록을 켜는 방법

forest 등록은 **준비했지만 꺼 뒀다.** 이 문서는 무엇이 준비돼 있고, 배포할 때 무엇을 어떤 순서로 켜는지 적는다. 배경과 소유자 결정은
[제안](proposals/2026-12-22-forest-onboarding.md)에, 포트는 [ports.md](ports.md)에 있다.

## 1. 지금 상태

`config/docker-targets.yml`의 `disabled_registrations`에 `forest` 등록이 있다. 백엔드, 관리 웹, Dagster 코드 서버, 배포 묶음 `core`·`admin`, 운영 콘솔,
동시 실행 상한이 들어 있고, 숲·산 수집기가 하나 이상 동작한 뒤 첫 배포에서 켠다. 공개 웹과 공개 API는 등록하지 않았다(6절).

활성 절만 읽는 곳에는 forest가 나타나지 않는다. 그래서 `ktdctl` 명령, 관리 화면, 공용 Dagster workspace, 지표 수집, 경보, 백업,
다음 n150 배포가 지금과 같다. 꺼 둔 블록에 오타가 있어도 다른 앱의 명령은 멈추지 않는다. 블록이 맞는지는 CI의
`backend/tests/test_disabled_registrations.py`가 켠 모양으로 합쳐서 확인한다.

함께 준비한 것과, 꺼져 있다는 근거는 다음과 같다.

| 준비한 것 | 위치 | 지금 영향이 없는 이유 |
|---|---|---|
| DB와 소유 역할 one-shot | compose `kor-travel-shared-db-init-forest` | profile `forest-init`. 필수 환경 변수가 없다 |
| RustFS bucket | `KOR_TRAVEL_FOREST_RUSTFS_BUCKET` | 비어 있으면 만들지 않는다 |
| 백업 좌표 | `standalone_backup._ROLE_CONFIG["forest"]` | `BACKUP_ROLES`에 없다 |
| 코드 서버 상태 볼륨 정책, 배포 프로필 | `persistent_dagster_state.py`, `core_candidate_profile.py` | `service_releases`에 forest가 없어 부를 수 없다 |

이 변경이 든 Manager를 **설치하는 것만으로 다시 만들어지는 컨테이너는 없다.** `rustfs-init` 정의에 빈 환경 변수가 하나 늘었지만 한 번 돌고 끝나는
작업이라 다음에 돌릴 때 반영된다.

## 2. 켜기 전에 있어야 하는 것

1. forest의 숲·산 수집기가 하나 이상 동작하고, 남은 교통 수집 스케줄은 모두 꺼져 있다. 켜져 있으면 transport와 같은 제공자를 두 번 부른다.
2. 소유자가 HAProxy 대상을 n150으로 맞췄다: `forest` → 12405, `forest-api` → 12401. Dagster 화면은 기존 공용 화면
   (`KTDM_PROD_URL_DAGSTER`)을 함께 쓰므로 forest 전용 주소가 없다. 맞게 가는지는 4절의 도메인 확인으로 본다.
3. n150의 12400~12499를 듣는 프로세스가 없다. PinVi의 `PINVI_PROMETHEUS_PORT` 기본값(12401)과 concierge의 `MCP_PORT` 기본값(12402)을 바꿨다.
4. 접속 예산을 다시 셌다([pg-connection-budget.md](pg-connection-budget.md) §3.3).
5. amd64 이미지를 개발 PC에서 만들었고 GDAL과 Playwright가 동작한다. 지금까지 이 코드는 arm64로만 운영했다.

## 3. 저장소에서 켜기(PR 하나)

1. `disabled_registrations.forest`의 각 키를 **같은 이름의 최상위 절**로 옮긴다: `observed_public_url_envs`, `dependency_order`,
   `containers`, `targets`, `service_releases`, `dagster_compute_log_retention`.
2. `dagster_tag_concurrency_limits`의 세 줄은 `config/dagster-shared/dagster.yaml`의 `tag_concurrency_limits`로 옮긴다. location 상한의
   순서와 값은 [dagster-tenant-fairness.md](dagster-tenant-fairness.md) §2에도 적는다. 블록을 지운다.
3. `standalone_backup.BACKUP_ROLES`, `scripts/run-standalone-backup.sh`의 허용 목록, `BackupHistoryPanel.tsx`의 주기표에 `forest`를 더한다.
4. 비밀번호 저장소는 따로 할 일이 없다. 앱 표에 이미 있고, 등록을 켜면 점검과 화면에 나타난다.
5. 파생물을 다시 만든다. 명령은 각 파일 머리말에 있다. 빠뜨리면 CI의 파생 시험이 떨어진다.
   - `config/dagster-shared/workspace.n150.yaml`과 compose의 workspace·instance digest
   - `docs/ports.md`의 forest 행에서 "꺼짐" 표시
6. 시험을 고친다. `test_disabled_registrations.py`에서 forest 시험은 활성 설정을 읽도록 바꾸고, 백업 role 집합을 고정한 시험에 forest를 더한다.

지표 수집은 이 PR에 넣지 않는다(5절).

## 4. n150에서 켜기

forest의 배포 스크립트는 첫 배포에 쓸 수 없다. 스크립트는 시작할 때 Manager에 등록된 주소와 release 표식(`service-release verify forest`)을
요구하는데, 둘 다 앱이 한 번 떠 있어야 생긴다. 그래서 **첫 기동만 손으로 하고, Manager 설치 → 공용 Dagster 수렴 → 표식 등록** 순서로 간다.
앱을 먼저 띄우므로 첫 기동이 실패해도 다른 앱과 다음 n150 배포에는 영향이 없다.

아래 명령은 n150의 `digitie` 셸에서 같은 셸로 이어서 돌린다.

```bash
KTDM=/opt/kor-travel-docker-manager
APP=/home/digitie/apps/kor-travel-forest
k() { sudo -n "$KTDM/backend/.venv/bin/ktdctl" "$@"; }
```

**1. Manager root `.env`에 값을 넣는다**(0600, root). `KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD`, `KOR_TRAVEL_FOREST_RUSTFS_BUCKET`,
`KTDM_PROD_URL_FOREST`, `KTDM_PROD_URL_FOREST_API`. 다른 앱의 비밀값을 복사하지 않는다.

**2. DB와 역할, bucket을 만든다.** `.env`와 DB 비밀번호 파일은 root만 읽으므로 Manager 폴더에서 sudo로 돌린다. 다시 돌리면 비밀번호가 입력한 값으로 바뀐다.

```bash
sudo sh -c "cd $KTDM && sed -n 's/^KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD=//p' .env | tail -n 1 |
  docker compose run --rm --no-deps -T kor-travel-shared-db-init-forest"
sudo sh -c "cd $KTDM && docker compose run --rm --no-deps -T rustfs-init"
docker volume create kor-travel-forest-dagster-state
```

**3. 앱 폴더와 이미지를 둔다.**

```bash
install -d -m 755 "$APP"
install -d -m 700 /home/digitie/apps/.kor-travel-forest-build
```

- 배포할 커밋의 `git archive`를 `$APP`에 풀고 `$APP/.env.prod`(0600, `digitie`)를 만든다. 항목은 forest의 `.env.prod.example`에 있다.
- 개발 PC에서 만든 amd64 이미지를 속도를 제한해 불러온다. 관리 웹 compose에는 이미지 이름이 없으므로 compose가 찾는 이름을 붙인다.

```bash
SHA=<배포할 forest 커밋 40자>
ADMIN=<관리 웹 이미지 ID sha256:…>
docker tag <백엔드 이미지 ID> "kor-travel-forest-backend:rel-${SHA:0:12}"
docker tag "$ADMIN" kor-travel-forest-forest-admin-web:latest
export RELEASE_SHA="$SHA" FOREST_ADMIN_RELEASE_SHA="$SHA" BACKEND_RUNTIME_IMAGE="kor-travel-forest-backend:rel-${SHA:0:12}"
export KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG="$(k dagster-instance-config show --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["path"])')"
cd "$APP"
core() { docker compose --project-name kor-travel-forest --env-file .env.prod -f docker-compose.yml -f docker-compose.shared.yml -f forest.override.yml "$@"; }
admin() { docker compose --project-name kor-travel-forest --env-file .env.prod -f docker-compose.forest-admin.yml "$@"; }
```

**4. 백엔드와 코드 서버를 띄운다.** migration(`migrate`)이 먼저 돌고, 실패하면 둘은 뜨지 않는다. 스케줄은 공용 Dagster에 연결하기 전이라 돌지 않는다.

```bash
core up -d --no-build --pull never --wait --wait-timeout 1200 backend dagster-code-server
curl -fsS http://127.0.0.1:12402/health
```

**5. 관리 웹을 처음 띄우기 전에** 비밀번호 해시와 저장소를 준비한다. 평문으로 띄우는 단계는 없다.

첫 비밀번호는 소유자가 직접 정한다. 비워 두면 아래 `prepare`가 터미널에서 묻는다. 다른 앱의 비밀번호를 첫 값으로 넣을 때는 개발 PC의 WSL에서 먼저 한 번
실행한다.

```bash
python3 scripts/seed-admin-password.py <원본 앱>@<원본 ssh 이름> <대상 앱>@<대상 ssh 이름>
```

- 원본 서버에서 지금 통하는 비밀번호를 해시로 바꿔 대상 앱의 env 파일(권한 600)에만 쓴다. 평문은 원본 서버를 떠나지 않고, 값과 해시는 화면, 명령 인자,
  로그, 셸 기록에 남지 않는다.
- 값이 이미 있거나, 파일이 없거나, 권한이 600이 아니면 바꾸지 않고 멈춘다.

그 다음 n150에서 저장소를 준비하고 띄운다. 해시가 이미 있으면 비밀번호를 묻지 않는다. 등록이 꺼져 있어도 이 명령은 돈다.

```bash
k ui-password prepare forest --image "$ADMIN" --confirm
k ui-password enable forest --image "$ADMIN" --confirm
admin config --format json | k ui-password gate forest --image "$ADMIN" &&
  admin up -d --no-build --pull never --wait --wait-timeout 300 forest-api-gateway forest-admin-web
```

관문이 0이 아니면 띄우지 않는다. 뜬 뒤 로그인과 버전 0을 확인한다([ui-password.md](ui-password.md) §3.7).

**6. 3절의 PR이 들어간 Manager를 설치한다**([prod-deployment.md](prod-deployment.md) §2). 설치만으로는 공용 Dagster가 바뀌지 않는다.
이 뒤로 7번까지 다른 배포를 끼우지 않는다. `rebuild-pinned`도 공용 Dagster를 수렴시키기 때문이다.

**7. 공용 Dagster에 연결한다**([prod-deployment.md](prod-deployment.md) §8.2). 먼저 3번의
`KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG` 줄을 다시 돌리고 코드 서버를 새 설정으로 한 번 다시 만든다.

```bash
core up -d --no-build --pull never --no-deps --force-recreate --wait --wait-timeout 1200 dagster-code-server
k dagster-plane converge --dry-run
k dagster-plane converge --confirm
```

공용 Dagster 화면에 `kor-travel-forest` 위치가 보이는지 확인하고, **남은 교통 스케줄을 모두 끈다.**

**8. 지금 도는 이미지를 표식으로 등록한다.** 이 뒤부터 forest의 배포 스크립트와 `service-release`를 쓸 수 있다.
스크립트는 `ui-password gate forest`를 부르고 `verify`에 `--ui-password-gated`를 붙여야 한다. 그 전의 스크립트는 여기서 막힌다([ui-password.md](ui-password.md) §1).

```bash
MIGRATE="$(docker image inspect -f '{{.Id}}' "$BACKEND_RUNTIME_IMAGE")"
k service-release adopt forest --confirm --oneshot-image "migrate=$MIGRATE"
k service-release verify forest --ui-password-gated --json
printf '%s\n' "$SHA" | tee .release-sha .forest-admin-release-sha >/dev/null && chmod 600 .release-sha .forest-admin-release-sha
```

**9. 확인한다.** `k targets validate --check-coordinates`, `k ops-monitor provision --target forest`, 백업 한 번과 복원 시험.

**10. 도메인을 확인한다.** 두 도메인이 forest의 맞는 포트로 가는지 본다. 도메인으로 받은 값과 n150의 포트에서 바로 받은 값이 같아야 한다.
개발 PC의 WSL에서 실행한다.

```bash
# n150 root .env에 넣은 두 주소와 같은 값(KTDM_PROD_URL_FOREST, KTDM_PROD_URL_FOREST_API). 끝의 경로는 뺀다.
WEB=https://forest.example.org API=https://forest-api.example.org
t() { grep -oiE '<title>[^<]*|"release_sha":"[^"]*"' | head -n 1; }
check() {
  printf '%s\n  도메인: %s\n  포트:   %s\n' "$1" "$(curl -sSL --max-time 15 "$1$3" 2>&1 | t)" \
    "$(ssh -n n150 "curl -sSL --max-time 15 http://127.0.0.1:$2$3" 2>&1 | t)"
}
check "$WEB" 12405 /login
check "$API" 12401 /health
```

| 도메인 | 포트 | 맞으면 |
|---|---:|---|
| `forest` | 12405 | 제목이 `kor-travel-forest admin`. 다른 앱의 제목이면 HAProxy가 아직 그 앱을 가리킨다 |
| `forest-api` | 12401 | `release_sha`가 배포한 forest 커밋이다. API는 화면 제목이 없다 |

두 줄이 모두 비어 있으면 확인한 것이 아니다. 앱이 떠 있는지 먼저 본다.

되돌리기: 6번 전이면 앱 컨테이너만 내린다. 6번 뒤면 스케줄을 끄고, 3절의 PR을 되돌린 Manager를 설치하고 7번의 수렴을 다시 한 뒤, 앱 컨테이너를 내린다.
순서를 바꾸면 공용 Dagster가 없는 코드 서버를 기다린다.

## 5. 지표와 경보

앱이 며칠 안정된 뒤 따로 켠다. 대상이 없는데 수집을 켜면 `up == 0` 경보가 울린다.

1. 앱의 `FOREST_METRICS_TOKEN`과 Manager root `.env`에 같은 값을 넣는다. 다른 앱의 토큰과 달라야 한다.
2. `services/prometheus_stage.py`의 `TARGETS`·`CREDENTIALS`와 CI의 가짜 secret 목록에 forest를 더하고, 컨테이너의 `metrics_enabled`를 켠다.
3. 규칙은 forest 저장소의 `deploy/prometheus/alerts.yml`에서 가져온다. forest에 없는 지표를 보는 규칙은 옮기지 않는다.

plane 감시([plane-watchdog.md](plane-watchdog.md))는 등록된 위치를 스스로 찾으므로 따로 더할 것이 없다. transport 전용 항목
`analytics_refresh_lag`만 forest에 적용되지 않는다.

## 6. 공개 웹과 공개 API

숲·산 공개 지도를 구현할 때까지 **띄우지도, 시험하지도, 등록하지도 않는다**(소유자 결정 2026-12-22). `12407`, `12408`은 [ports.md](ports.md)에 예약만 했다.
상태 확인, 감시, 경보, 배포 대상, 비밀번호 준비 어디에도 들어 있지 않다. `fr`, `fr-api` 도메인은 공개 지도를 구현한 뒤에 확인한다.

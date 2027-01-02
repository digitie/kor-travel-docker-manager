# kor-travel-forest 등록과 첫 배포

이 문서는 forest 등록에 무엇이 들어 있고, n150의 첫 배포를 어떤 순서로 하는지 적는다. 배경과 소유자 결정은
[제안](proposals/2026-12-22-forest-onboarding.md)에, 포트는 [ports.md](ports.md)에 있다.

## 1. 지금 상태

forest 등록은 저장소에서 **켜져 있다.** 이 등록은 **forest 컨테이너가 n150에서 모두 정상이 된 뒤에만 병합하고 설치한다**(4절 6번). 설치 전의 n150에는 영향이 없다.

| 등록한 것 | 위치 |
|---|---|
| 백엔드, 관리 웹, Dagster 코드 서버, 배포 묶음 `core`·`admin`, 운영 콘솔, 실행 기록 보존 | `config/docker-targets.yml`의 각 절 |
| 공용 Dagster의 위치와 동시 실행 상한 1 | `config/dagster-shared/workspace.n150.yaml`, `config/dagster-shared/dagster.yaml` |
| DB와 소유 역할 one-shot(profile `forest-init`) | compose `kor-travel-shared-db-init-forest` |
| 백업 | `standalone_backup.BACKUP_ROLES`, `scripts/run-standalone-backup.sh`, 백업 이력 화면의 주기표 |
| 코드 서버 상태 볼륨 정책, 배포 프로필 | `persistent_dagster_state.py`, `core_candidate_profile.py` |

중앙 Prometheus가 지표를 수집하고 경보를 평가한다(5절). 공개 지도는 앱과 따로 등록했다(6절). forest는 RustFS와 Valkey를 쓰지 않는다. 앱이 갖는 볼륨은 코드 서버
상태와 관리자 비밀번호 둘이다.

## 2. 켜기 전에 있어야 하는 것

1. 배포할 forest 커밋이 병합됐고 CI를 통과했다. 수집 일정 3개와 재실행 센서 `forest_collection_rerun`은 정지 상태로,
   나머지 센서 4개는 켜진 상태로 등록된다. 일정은 Map이 forest의 자료로 바꾼 뒤에 켜고, 일정을 켤 때 재실행 센서도 함께 켠다.
2. 소유자가 HAProxy 대상을 n150으로 맞췄다: `forest` → 12405, `forest-api` → 12401. Dagster 화면은 기존 공용 화면
   (`KTDM_PROD_URL_DAGSTER`)을 함께 쓰므로 forest 전용 주소가 없다. 맞게 가는지는 4절의 도메인 확인으로 본다.
3. n150의 12400~12499를 듣는 프로세스가 없다. PinVi의 `PINVI_PROMETHEUS_PORT` 기본값(12401)과 concierge의 `MCP_PORT` 기본값(12402)을 바꿨다.
4. 공용 PostgreSQL의 접속 최고를 다시 쟀고 62 이하다([pg-connection-budget.md](pg-connection-budget.md) §3.3).
5. 백엔드와 관리 웹의 amd64 이미지를 개발 PC에서 만들었다.
6. API gateway가 쓰는 nginx 이미지가 n150에 있다. 첫 기동은 `--pull never`라 없으면 5번에서 멈춘다. 이름과 digest는 forest의
   `docker-compose.forest-admin.yml`에 있다. `docker image inspect <이름@digest>`로 보고, 없으면 미리 받는다.
7. 설치할 Manager가 쓰는 공용 Dagster 이미지 `kor-travel-dagster-host:<태그>`가 n150에 있다. n150에서는 이 이미지를 빌드하지 않으므로, 없으면
   7번의 `converge`가 아무것도 바꾸지 않고 멈춘다. 설치할 커밋의 Manager 폴더에서, 개발 PC의 WSL로 만들어 옮긴다.

   ```bash
   TAG="$(python3 scripts/dagster_host_image.py tag | python3 -c 'import json,sys; print(json.load(sys.stdin)["compose_tag"])')"
   ssh n150 docker image inspect -f '{{.Id}}' "kor-travel-dagster-host:${TAG:?}"      # 나오면 아래 두 줄은 건너뛴다
   python3 scripts/dagster_host_image.py build --platform linux/amd64 --output-dir ~/ktdm-dagster-host-dist
   python3 scripts/dagster_host_image.py load --ssh n150 ~/ktdm-dagster-host-dist/"kor-travel-dagster-host_${TAG:?}_amd64.tar"
   ```

## 3. 설치할 때 바뀌는 것

설치만으로 다시 만들어지는 컨테이너는 없다. 공용 Dagster는 4절 7번의 `converge`나 다음 `rebuild-pinned`에서 forest를 기다리기 시작한다.

위치 상한을 더하면서 공용 설정 파일 `dagster.yaml`의 digest도 바뀐다. 이 파일은 두 서버가 함께 쓴다.

- **n150**: Map, PinVi, Concierge의 코드 서버는 지금 그대로 돌다가 다음에 각자 배포할 때 다시 만들어질 수 있다. 상한 값은 그대로라 동작은 같다.
- **odroid**: 이 Manager를 odroid에도 설치하면 같은 이유로 다음 `converge`나 배포 때 공용 Dagster와 코드 서버가 다시 만들어진다. forest는 odroid의
  위치 목록에 없으므로 odroid의 Dagster가 forest를 기다리지는 않는다.

forest가 없거나 멈춰 있을 때 다른 앱에 생기는 일은 다음과 같다. 공용 Dagster 줄을 뺀 나머지는 `backend/tests/test_forest_registration.py`가 확인한다.
**공용 Dagster 줄은 시험이 아니라 연습에서 본 것이다.** 2026-12-22에 격리한 Docker에서 이 문서의 순서대로 띄우고, 다른 세 앱의 코드 서버는 1분마다 도는 일정 하나를
가진 것으로 흉내 냈다. forest 코드 서버를 멈추자 약 8분 뒤 daemon과 webserver가 `unhealthy`가 됐고, 13분 동안 세 앱의 실행은 계속 성공했다. forest를 다시
띄우자 둘 다 스스로 `healthy`로 돌아왔다. 실제 앱의 일정으로는 확인하지 않았다.

| 보는 곳 | forest가 없거나 멈춤 | 다른 앱 |
|---|---|---|
| 관리 화면의 상태 | 백엔드는 줄이 남아 `not_created`나 `exited`로 보인다. **코드 서버, 관리 웹, gateway는 도는 동안에만 보이고, 멈추면 줄이 사라진다** | 그대로다 |
| `ktdctl status forest` | 백엔드만 묻는다. 멈췄으면 줄 없이 종료 코드 0이고, 앱 폴더가 없으면 1이다. 나머지 셋은 `docker ps -a`로 본다 | 그대로다. `all`과 다른 대상의 명령은 forest를 띄우지 않는다 |
| 수집 경보(plane watchdog) | 한 번도 돌지 않았으면 조용하다. 돌다가 멈추면 forest의 tick 정지 경보만 난다 | 그대로다 |
| 공용 Dagster(`converge` 뒤) | daemon과 webserver가 `unhealthy`가 된다. 둘의 상태 확인이 등록된 코드 서버를 모두 기다린다 | 일정과 실행은 계속된다. 다만 공용 Dagster가 정상인지 먼저 보는 배포 점검이 멈춘다 |
| `ops-monitor provision`·`verify` | DB가 없으면 forest만 `absent`이고 종료 코드가 1이다 | 나머지 앱은 끝까지 처리한다 |
| `targets validate --check-coordinates` | 앱 폴더가 없으면 실패한다 | 이 옵션을 뺀 `targets validate`는 통과한다 |
| 서버 밖 백업 | 백업이 아직 없으면 forest 줄만 실패다 | 나머지는 그대로 옮긴다 |

공용 Dagster 줄은 forest만의 일이 아니다. 등록된 앱의 코드 서버가 하나라도 멈추면 똑같이 된다(`docker-compose.yml`의 두 상태 확인). 점검 간격 때문에
**빠르면 6분 뒤** `unhealthy`가 되고, 코드 서버가 돌아오면 다음 점검에서(webserver는 약 90초, daemon은 약 6분 안에) 풀린다. 자동으로 다시 시작하는 것은 없다.
그동안 n150의 `~/preflight.sh`가 실패해 Map·PinVi 재구축을 시작할 수 없고, `dagster-plane converge --confirm`은 종료 코드 2로 끝난다.

그래서 forest 컨테이너가 모두 정상일 때 설치하고, 7번까지 이어서 끝낸다. 설치하면 디스크의 위치 목록과 설정은 새것이 되지만, 도는 공용 Dagster는 옛 digest로
만들어진 그대로다. 그 사이에 서버나 두 컨테이너가 다시 시작되면 새 파일과 옛 digest가 달라 `unhealthy`가 된다. 이때도 7번의 `converge`로 고친다.

## 4. n150에서 켜기

forest의 배포 스크립트는 첫 배포에 쓸 수 없다. 스크립트는 시작할 때 Manager에 등록된 주소와 release 표식(`service-release verify forest`)을
요구하는데, 둘 다 앱이 한 번 떠 있어야 생긴다. 그래서 **첫 기동만 손으로 하고, Manager 설치 → 공용 Dagster 수렴 → 표식 등록** 순서로 간다.
앱을 먼저 띄우므로 첫 기동이 실패해도 다른 앱과 다음 n150 배포에는 영향이 없다.

등록 PR(#759)은 5번이 끝난 뒤에 병합한다. 먼저 병합하면 다른 일로 하는 Manager 설치에 등록이 딸려 가 공용 Dagster가 없는 forest를 기다린다. 1~5번은 등록이
없는 지금의 `main`으로 돌아가고, 등록이 필요한 것은 6번부터다(`converge`, `service-release`, `ops-monitor`, forest 백업).

아래 명령은 n150의 `digitie` 셸에서 같은 셸로 이어서 돌린다. `${이름:?}`는 값이 비어 있으면 그 명령을 돌리지 않고 멈춘다. 멈추면 그 값을 정한
단계부터 다시 한다.

```bash
KTDM=/opt/kor-travel-docker-manager
APP=/home/digitie/apps/kor-travel-forest
k() { sudo -n "$KTDM/backend/.venv/bin/ktdctl" "$@"; }
```

**1. Manager root `.env`에 값을 넣는다**(0600, root). `KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD`,
`KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`, `KT_OPS_LIVE_TICKET_SECRET_FOREST`, `KTDM_PROD_URL_FOREST`,
`KTDM_PROD_URL_FOREST_API`. 다른 앱의 비밀값을 복사하지 않는다. 뒤의 둘은 공개 주소이고 앞의 셋은 새로 만든다. 만든 값은 화면에 띄우지 않는다.

| 이름 | 형식 | 만드는 법 |
|---|---|---|
| `KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD` | 영문, 숫자, `. _ ~ -`만. DB 주소에 그대로 들어간다. 다른 글자가 있으면 2번이 멈춘다 | `openssl rand -hex 32` |
| `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY` | Fernet 키(44자). 키를 저장한 뒤에는 바꾸거나 지우지 않는다 | [`.env.example`](../.env.example)의 같은 이름 위 설명 |
| `KT_OPS_LIVE_TICKET_SECRET_FOREST` | 32바이트 이상 | [ops-console-prerequisites.md](ops-console-prerequisites.md) §4.3 |

**2. DB와 역할, 상태 볼륨을 만든다.** `.env`와 DB 비밀번호 파일은 root만 읽으므로 Manager 폴더에서 sudo로 돌린다. 다시 돌리면 비밀번호가 입력한 값으로 바뀐다.

```bash
sudo sh -c "cd ${KTDM:?} && sed -n 's/^KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD=//p' .env | tail -n 1 |
  docker compose run --rm --no-deps -T kor-travel-shared-db-init-forest"
docker volume create kor-travel-forest-dagster-state
STATE="$(docker volume inspect -f '{{.Mountpoint}}' kor-travel-forest-dagster-state)"
sudo install -d -m 755 -o 0 -g 0 "${STATE:?}"
sudo install -d -m 755 -o 10001 -g 10001 "${STATE:?}/artifacts" "${STATE:?}/compute_logs"
sudo sh -c "[ -e '${STATE:?}/.ktdm-state-generation' ] || { openssl rand -hex 16 > '${STATE:?}/.ktdm-state-generation' && chmod 444 '${STATE:?}/.ktdm-state-generation'; }"
```

볼륨은 만들기만 하면 비어 있다. 앱은 uid 10001로 돌아 root 소유인 볼륨에 폴더를 만들지 못하므로 두 폴더를 먼저 만든다. 볼륨 자체는 root 소유로 둔다. Manager가 확인한다. 표식 파일
`.ktdm-state-generation`이 없으면 다음 배포의 `apply-core-candidate`가 거절한다.

**3. 앱 폴더와 이미지를 둔다.**

```bash
install -d -m 755 "${APP:?}"
install -d -m 700 /home/digitie/apps/.kor-travel-forest-build
sudo install -d -m 750 -o 10001 -g 10001 "${APP:?}/backups"      # 앱이 백업을 쓰는 폴더
```

- 배포할 커밋의 `git archive`를 `$APP`에 풀고 `$APP/.env.prod`(0600, `digitie`)를 만든다. 항목과 설명은 forest의 `.env.prod.example`을 따른다.
  - `DATABASE_URL`의 비밀번호는 1번의 `KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD`와 같은 값이다.
  - `KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD`는 Manager root `.env`의 같은 이름과 같은 값이다.
  - `FOREST_ADMIN_WRITE_TOKEN`은 반드시 새로 만들어 넣는다(`openssl rand -hex 32`). 비우면 앱은 뜨지만 관리 화면의 조회와 실행이 모두 막힌다.
  - `FOREST_UI_TRUST_PROXY`는 `.env.prod.example`의 값으로 둔다. 바꾸려면 10번까지 마친 뒤 값을 바꾸고 관리 웹을 다시 만들어 10번의 "프록시 설정 확인"을 한다.
  - `FOREST_DAGSTER_NATIVE_RECOVERY_REPOSITORY_ORIGIN_ID`는 비워 둔다. 나중에 넣는 방법은 4.1절에 있다.
  - `FOREST_UI_PASSWORD`는 비워 둔다. 5번이 해시를 작은따옴표로 감싸 넣는다. 손으로 넣을 때도 감싼다. 안 감싸면 compose가 `$` 뒤를 지운다.
  - 운영 콘솔 값은 아래 표대로 넣는다. 넣지 않아도 앱은 뜨지만 운영 화면의 지표와 실시간 표시가 비어 있다.

| 운영 콘솔 변수 | 값 |
|---|---|
| `OPS_TELEMETRY_ENABLED`, `OPS_BRIDGE_ENABLED` | `true` |
| `KT_OPS_LIVE_TICKET_SECRET` | Manager root `.env`의 `KT_OPS_LIVE_TICKET_SECRET_FOREST`와 같은 값. 32바이트 이상으로 새로 만들고, 관리 토큰(`FOREST_ADMIN_WRITE_TOKEN`)이나 다른 앱의 값과 달라야 한다 |
| `KT_OPS_LIVE_ALLOWED_ORIGINS` | 관리 웹의 공개 주소. `FOREST_UI_PUBLIC_ORIGIN`과 같다 |
| `FOREST_OPS_LIVE_URL` | `wss://<forest-api 도메인>/v1/ops/live` |
| `KT_OPS_PROMETHEUS_URL` | n150의 다른 앱과 같다. 등록 전이라 `k ops-console env map`이 보여 주는 값을 옮긴다 |
| `KT_OPS_TELEGRAM_BOT_TOKEN`, `KT_OPS_TELEGRAM_CHAT_ID` | Manager root `.env`의 같은 이름과 같은 값 |

6번 뒤에는 `k ops-console env forest`로 이 앱의 값을 다시 대조한다. 고치면 백엔드와 관리 웹을 다시 만들어야 반영된다.

- 개발 PC에서 만든 amd64 이미지를 속도를 제한해 불러온다. 관리 웹 compose에는 이미지 이름이 없으므로 compose가 찾는 이름을 붙인다.

```bash
SHA=<배포할 forest 커밋 40자>
ADMIN=<관리 웹 이미지 ID sha256:…>
docker tag <백엔드 이미지 ID> "kor-travel-forest-backend:rel-${SHA:0:12}"
docker tag "${ADMIN:?}" kor-travel-forest-forest-admin-web:latest
export RELEASE_SHA="${SHA:?}" FOREST_ADMIN_RELEASE_SHA="${SHA:?}" BACKEND_RUNTIME_IMAGE="kor-travel-forest-backend:rel-${SHA:0:12}"
export KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG="$(k dagster-instance-config show --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["path"])')"
export KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY="$(sudo -n sed -n 's/^KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY=//p' "$KTDM/.env" | tail -n 1)"
cd "${APP:?}"
core() { : "${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:?암호화 키가 비어 있다. 1번을 먼저 하고 3번의 키 줄을 다시 돌린다}" && docker compose --project-name kor-travel-forest --env-file .env.prod -f docker-compose.yml -f docker-compose.shared.yml -f forest.override.yml "$@"; }
admin() { docker compose --project-name kor-travel-forest --env-file .env.prod -f docker-compose.forest-admin.yml "$@"; }
```

**4. 백엔드와 코드 서버를 띄운다.** migration(`migrate`)이 먼저 돌고, 실패하면 둘은 뜨지 않는다. 스케줄은 공용 Dagster에 연결하기 전이라 돌지 않는다.

```bash
core up -d --no-build --pull never --wait --wait-timeout 1200 backend dagster-code-server
core exec -T backend alembic current     # 0001_initial (head)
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

그 다음 n150에서 저장소를 준비하고 띄운다. 해시가 이미 있으면 비밀번호를 묻지 않는다. 이때 설치돼 있는 Manager에는 등록이 아직 없지만 이 명령은 돈다.

```bash
k ui-password prepare forest --image "$ADMIN" --confirm
k ui-password enable forest --image "$ADMIN" --confirm
admin config --format json | k ui-password gate forest --image "$ADMIN" &&
  admin up -d --no-build --pull never --wait --wait-timeout 300 forest-api-gateway forest-admin-web
```

관문이 0이 아니면 띄우지 않는다. 뜬 뒤 로그인과 버전 0을 확인한다([ui-password.md](ui-password.md) §3.8).

**6. 등록 PR을 병합하고 그 커밋의 Manager를 설치한다**([prod-deployment.md](prod-deployment.md) §2). 먼저 네 컨테이너가 모두 `healthy`인지 본다. 하나라도 아니면
병합도 설치도 하지 않는다.

```bash
docker inspect -f '{{.Name}} {{.State.Health.Status}}' kor-travel-forest-{backend,dagster-code-server,forest-api-gateway,forest-admin-web}-1
```

설치만으로는 공용 Dagster가 바뀌지 않는다.
병합부터 7번까지 다른 배포나 다른 Manager 설치를 끼우지 않는다. `rebuild-pinned`도 공용 Dagster를 수렴시키기 때문이다.

**7. 공용 Dagster에 연결한다**([prod-deployment.md](prod-deployment.md) §8.2). 먼저 3번의
`KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG` 줄을 다시 돌리고 코드 서버를 새 설정으로 한 번 다시 만든다.

```bash
core up -d --no-build --pull never --no-deps --force-recreate --wait --wait-timeout 1200 dagster-code-server && unset KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY
k dagster-plane converge --dry-run
k dagster-plane converge --confirm
```

첫 줄이 실패하면 코드 서버가 정상이 아닌 것이다. 고칠 때까지 `converge`를 돌리지 않는다. `--dry-run`의 `images`가 모두 `ready`인지 보고 `--confirm`을 돌린다. 아니면 2절 7번의 이미지를 먼저 옮긴다.
코드 서버가 뜨면 암호화 키를 셸에서 지운다. 그 뒤에 `core`를 다시 쓰려면 3번의 키 줄부터 다시 돌린다.

공용 Dagster 화면에 `kor-travel-forest` 위치가 보이는지 확인한다. 일정 3개와 센서 `forest_collection_rerun`은 정지, 나머지 센서 4개
(`forest_worker_recovery`와 `forest_infra_retry_…` 3개)는 켜짐이어야 한다. 일정을 켤 때 재실행 센서도 함께 켠다. 꺼 두면 실패한 수집이 예약한
시각에 다시 돌지 않는다.

**8. 지금 도는 이미지를 표식으로 등록한다.** 이 뒤부터 배포는 4.1절의 방법으로 한다.

```bash
MIGRATE="$(docker image inspect -f '{{.Id}}' "$BACKEND_RUNTIME_IMAGE")"
k service-release adopt forest --confirm --oneshot-image "migrate=${MIGRATE:?}"
k service-release verify forest --ui-password-gated --json
printf '%s\n' "${SHA:?}" | tee .release-sha .forest-admin-release-sha >/dev/null && chmod 600 .release-sha .forest-admin-release-sha
```

**9. 확인하고 백업을 시험한다.** `k targets validate --check-coordinates`와 `k ops-monitor provision --target forest`를 돌린다.
공개 지도를 띄우기 전에는(6절) 앞의 명령이 종료 코드 1로 끝난다. 출력이 `forest-public`의 `working_dir` 한 줄뿐이면 예상한 결과다. 다른 줄이 있으면 고친다.

**forest DB는 자동으로 백업하지 않는다**(소유자 결정 2026-12-23). 수집한 자료는 원천에서 다시 받을 수 있다.
관리 화면에서 저장한 제공자 키는 수집으로 돌아오지 않는다. DB를 잃으면 키를 다시 넣어야 한다.
배포 전에도 따로 뜨지 않고, 필요할 때만 `digitie`로 `sudo` 없이 손으로 돌린다.

```bash
f() { KTDM_BACKUP_ROOT=/home/digitie/backups KTDM_HOST=n150 "$KTDM/backend/.venv/bin/ktdctl" db-backup "$@"; }
f create forest && f rehearse-restore forest     # 뜬 것을 임시 DB에 복원해 보고, 그 DB는 스스로 지운다
f list forest
```

`create`는 옛 백업을 지우지 않는다. 손으로 정리할 때만 `f gc forest --keep 3`처럼 남길 개수를 준다. `run-standalone-backup.sh forest <개수>`는 뜬 뒤 그 개수만
남기고 지우므로 쓰지 않는다. 관리 화면의 백업 이력은 forest가 오래돼도 경고하지 않는다.

비밀번호 저장소(`ui_password`)는 매일 자동으로 백업한다. 폴더 권한은 [ui-password.md](ui-password.md) §5를 따른다. 먼저 cron과 같은 계정과 명령으로 한 번 돌려 0인지 보고,
`digitie`의 crontab(`crontab -e`)에 더한다. 그 서버에 이미 있으면 더하지 않는다.

```cron
20 3 * * * KTDM_BACKUP_ROOT=/home/digitie/backups KTDM_HOST=n150 /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh ui_password 14 >>/home/digitie/backups/ui_password.log 2>&1
```

다음 날 `/home/digitie/backups/ui_password`에 새 파일이 생겼는지 본다. 없으면 같은 이름의 `.log`를 본다.

**첫 수집과 일정.** 일정 3개는 모두 정지 상태로 등록된다. 배포한 날에는 켜지 않고, 배포 담당이 관리 화면의 운영 콘솔에서 작업을 하나씩 손으로 한 번 실행한다. 상태 볼륨에
실행 로그가 하나도 없으면 다음 배포의 `apply-core-candidate`가 거절하므로 빼지 않는다. 작업 이름과 받는 건수는 forest의 `docs/runbooks/deployment.md` "첫 배포"에 있다.

1. 휴양림을 실행한다. 끝나면 실행 상태가 성공인지, 화면의 건수가 문서의 건수와 비슷한지, 목록과 지도가 보이는지 확인한다.
2. 숲길 코스, 숲길 지점을 같은 방법으로 차례로 실행한다. 앞의 것이 성공한 뒤에 다음을 실행한다. 지점이 제공자의 504로 실패하면 같은 날 다시 실행한다. 받은 페이지부터 이어받는다.
3. 공용 Dagster에서 세 실행의 위치가 `kor-travel-forest`인지, 다른 앱의 일정이 그대로 도는지 본다.

세 실행이 모두 성공하면 배포 담당이 관리 화면의 운영 콘솔에서 일정 세 개와 센서 `forest_collection_rerun`을 함께 켠다. Map의 전환은 기다리지 않는다. 켜는 순간에는 수집하지
않고 다음 정기 시각부터 돈다.

**첫 수집 전에 백엔드를 고쳐야 하면** 위 이유로 `apply-core-candidate`를 쓸 수 없다. 새 커밋과 새 백엔드 이미지로 3번과 4번을 다시 하고(`ADMIN`은 지금 도는
관리 웹 이미지 그대로), 아래처럼 바뀐 이미지를 등록한다. `--replace-current`가 없으면 전에 등록한 이미지와 다르다고 거절한다. 끝나면 암호화 키를 셸에서 지운다.

```bash
MIGRATE="$(docker image inspect -f '{{.Id}}' "$BACKEND_RUNTIME_IMAGE")"
k service-release adopt forest --confirm --replace-current --oneshot-image "migrate=${MIGRATE:?}"
k service-release verify forest --ui-password-gated --json
printf '%s\n' "${SHA:?}" > .release-sha
unset KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY
```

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

**프록시 설정 확인.** `FOREST_UI_TRUST_PROXY`를 바꿨으면 앞단 프록시가 클라이언트 주소를 바르게 넘기는지 본다. n150과 다른 망(예: 휴대전화 테더링)에 붙은
PC에서 문서용 주소를 넣어 한 번 틀리게 로그인한다. 401이 나와야 한다.

```bash
curl -sS -o /dev/null -w '%{http_code}\n' --max-time 15 -H "Origin: ${WEB:?}" -H 'X-Forwarded-For: 192.0.2.1' \
  -H 'Content-Type: application/json' -d '{"username":"proxy-check","password":"proxy-check"}' "${WEB:?}/api/auth/login"
```

관리 화면의 설정 > 로그인 기록에서 방금 남은 실패의 "클라이언트"를 본다. 그 PC의 실제 바깥 주소면 맞다. 넣은 주소가 그대로면 프록시 설정이
다르다. n150에서 `.env.prod`의 값을 되돌리고 `admin up -d --no-build --pull never --no-deps forest-admin-web`으로 관리 웹을 다시 만든 뒤 프록시 설정을 고친다.

되돌리기: 6번 전이면 앱 컨테이너만 내린다. 6번 뒤면 켠 일정과 센서를 끄고, forest 등록을 되돌린 Manager를 설치하고 7번의 수렴을 다시 한 뒤, 앱 컨테이너를 내린다.
순서를 바꾸면 공용 Dagster가 없는 코드 서버를 기다린다.

### 4.1 그다음 배포

명령의 정본은 forest의 `docs/runbooks/deployment.md` "이후 배포"다. Manager 쪽에서 알아 둘 것만 적는다.

| 바꾸는 것 | 방법 |
|---|---|
| 백엔드, 코드 서버 | `ktdctl service-release apply-core-candidate forest`. `--dry-run` 다음 `--confirm`([service-current-release.md](service-current-release.md)) |
| 관리 웹, API gateway | forest의 `scripts/deploy-forest-admin-prod.sh`. 이미지 ID 두 개(`PREBUILT_ADMIN_WEB_IMAGE_ID`, `PREBUILT_GATEWAY_IMAGE_ID`)를 꼭 넘긴다. 기본값이 미리 만든 이미지로 바꾸는 방식이라 `DEPLOY_MODE`는 적지 않는다 |

- 코드 서버를 바꾸는 배포는 6분 안에 코드 서버가 `healthy`로 돌아와야 한다. 넘기면 공용 Dagster가 `unhealthy`로 보이고 Map·PinVi 재구축이 막힌다(3절).
  다른 앱의 배포와 겹치지 않게 하고, 오래 걸리면 이전 이미지로 되돌린다.
- 위 방법은 수집을 한 번이라도 돌린 뒤에 쓴다. 그 전에 백엔드를 고칠 때는 9번의 "첫 수집 전에"를 따른다.
- forest의 `scripts/deploy-prod.sh`는 `DEPLOY_MODE=deploy`를 거절한다. 코드 서버에 상태 볼륨이 붙어 있기 때문이다.
- `apply-core-candidate`는 migration을 돌리지 않고, DB가 후보의 최신 revision이 아니면 멈춘다. 스키마를 바꾸는 배포는 일정을 멈추고 실행이 끝난 뒤,
  새 이미지로 `migrate`를 먼저 한 번 돌린다. 3번의 준비를 새 커밋으로 다시 한 셸에서 `core run --rm --no-deps migrate`다. 끝나면 암호화 키를 셸에서 지운다.
- 일정이나 센서가 늘거나 줄어든 배포는 교체 뒤 검사에서 거절된다. 이름을 코드(`service_release_core_candidate.py`)에 적은 것만 받는다. 지금 받는 것은 두 묶음이다.
  - 숲·산 이전(forest #36)의 작업 12개: 일정은 정지로, 재시도 센서는 켜진 채로 24개가 한꺼번에 생겨야 한다. 배포한 뒤 forest의 것은 32개(일정 15, 센서 17)다.
  - 보강 자료(forest #73)의 일정 23개: 모두 정지로 한꺼번에 생겨야 한다. 새 센서는 없다. 배포한 뒤 forest의 것은 55개(일정 38, 센서 17)다.
- 숲·산 이전 배포는 forest의 일정과 센서를 멈추고 도는 실행이 끝난 뒤 `migrate`(`0002_place_ids`)와 `apply-core-candidate`를 **바로 이어서** 한다. 그 사이에 이전
  백엔드가 다시 시작하면 뜨지 않는다. `converge`나 다른 컨테이너 변경을 겹치지 않는다.
- 숲·산 이전 배포 뒤에는 24개가 없는 이전 이미지로 `apply-core-candidate`를 쓸 수 없다. 스키마도 바뀌어 이전 이미지는 그대로는 뜨지 않는다. 고친 이미지로 나아가는 것이
  기본이다. 교체가 거절된 직후이고 Map 번호를 이어받기 전이면 아래처럼 손으로 되돌릴 수 있다.
- 보강 자료 배포 뒤에도 23개가 없는 이전 이미지로는 `apply-core-candidate`를 쓸 수 없다. 고친 이미지로 나아간다.
- 백엔드와 코드 서버의 환경은 도는 컨테이너의 값이 그대로 옮겨 간다. `.env.prod`를 고쳐도 이 명령으로는 반영되지 않는다.
- `FOREST_DAGSTER_NATIVE_RECOVERY_REPOSITORY_ORIGIN_ID`를 나중에 넣으면 센서가 하나 늘어 위 명령으로는 바꿀 수 없다. forest의 일정과 센서를 멈추고
  도는 실행이 끝난 뒤 `.env.prod`를 고치고, 3번의 준비를 한 셸에서 7번의 `core up … dagster-code-server`로 코드 서버를 손수 다시 만든다. 다음 배포부터
  실행 상태 기록에 forest의 것을 9개 적는다.
- `service-release recreate forest --group core`는 쓰지 않는다. Manager root `.env`의 암호화 키를 읽지 않아, 저장한 제공자 키를 풀지 못하게 된다.
- 관리 웹 스크립트는 `verify forest --ui-password-gated`와 `ui-password gate forest`를 부른다. 둘 중 하나라도 통과하지 못하면 컨테이너를 바꾸지 않는다
  ([ui-password.md](ui-password.md) §1).

**일정을 멈추고 되살리는 도구.** forest의 `scripts/_common/dagster_quiesce.py`(Common 도구의 사본)를 쓴다. `pause`, `check`, `restore`에는 같은 상태 파일을 준다. `status`는 `--state` 없이 부른다.
도구 두 파일(`dagster_quiesce.py`, `dagster_deploy_runs.py`)과 상태 파일은 앱 폴더 밖에 복사해 두고 거기서 부른다. 앱 폴더를 앞 커밋으로 되돌리면 도구가 없어져 `restore`를 할 수 없다.

```bash
python3 <앱 폴더 밖의 폴더>/dagster_quiesce.py --location kor-travel-forest \
  --code-server kor-travel-forest-dagster-code-server-1 pause --state <상태 파일의 절대 경로>
```

`restore`가 종료 코드 6으로 끝나면 켤 것은 켰지만 이름이나 상태가 예상과 다른 것이다. 새 일정이 켜진 채 생겼거나 `--expect-added`에 적지 않은 이름이 있을 때다. 새 재시도 센서가 켜진 채 생긴 것은 문제가 아니며, 늘어난 이름을 `--expect-added`에 모두 적으면 0으로 끝난다. 4는 꺼진 것이 남았거나 켜졌는지
확인하지 못한 것이다. 어느 쪽이든 `status`로 확인한다. `reset`을 쓰지 않으므로 되살린 것은 "직접 켬"으로 남는다.

**숲·산 이전 배포가 거절됐을 때 이전 이미지로 되돌리기.** Map 번호를 이어받은 뒤에는 쓰지 않는다. 이어받은 번호가 지워진다. 컨테이너가 바뀌기 전에 거절됐으면
원인을 고쳐 다시 하고, 다시 할 수 없을 때만 되돌린다. 3번의 준비를 **새** 커밋으로 한 셸에서 두 컨테이너를 멈추고 스키마를 내린다.

```bash
core stop backend dagster-code-server
core run --rm --no-deps migrate alembic downgrade 0001_initial
```

이어서 3번의 준비를 **이전** 커밋(`SHA`)으로 다시 하고 띄운다. `$APP`의 파일도 이전 커밋의 것으로 되돌린다. `ADMIN`은 지금 도는 관리 웹 이미지 그대로다.

```bash
core up -d --no-build --pull never --no-deps --wait --wait-timeout 1200 backend dagster-code-server
core exec -T backend alembic current     # 0001_initial (head)
MIGRATE="$(docker image inspect -f '{{.Id}}' "$BACKEND_RUNTIME_IMAGE")"
k service-release adopt forest --confirm --replace-current --oneshot-image "migrate=${MIGRATE:?}"
k service-release verify forest --ui-password-gated --json
printf '%s\n' "${SHA:?}" > .release-sha
unset KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY
```

코드 서버를 멈춘 때부터 6분 안에 끝낸다. 넘기면 공용 Dagster가 `unhealthy`로 보인다. 공용 Dagster에 forest의 일정 3개와 센서 5개가 보이면
위 도구의 `restore`로 멈추기 전 상태로 되돌린다.

**실행 상태 기록(`--receipt`) 예시.** forest는 처음부터 볼륨을 쓰므로 `version`은 2이고 `state.seed`를 넣지 않는다. 넣으면 거절된다. 이미지만 되돌릴
때도 같은 모양이다. 파일은 root 소유, 권한 600으로 둔다.

```json
{
  "version": 2,
  "release_sha": "<배포할 forest 커밋 40자>",
  "images": {
    "backend": "<백엔드 이미지 ID>",
    "dagster-code-server": "<백엔드와 같은 이미지 ID>"
  },
  "schema_revisions": ["0001_initial"],
  "instigators": [
    {"location": "kor-travel-forest", "repository": "<repository 이름>", "kind": "schedule", "name": "<일정 이름>", "status": "STOPPED"},
    {"location": "kor-travel-forest", "repository": "<repository 이름>", "kind": "sensor", "name": "<센서 이름>", "status": "STOPPED"}
  ],
  "state": {
    "source_container": "<지금 도는 코드 서버의 컨테이너 ID 64자리>",
    "volume": {
      "name": "kor-travel-forest-dagster-state",
      "driver": "local",
      "scope": "local",
      "mountpoint": "<볼륨의 Mountpoint>",
      "createdAt": "<볼륨의 CreatedAt>",
      "generation": "<표식 파일의 32자리>"
    }
  }
}
```

- `schema_revisions`는 배포할 커밋의 최신 revision이다. DB도 같아야 한다.
- `instigators`에는 forest만이 아니라 공용 Dagster의 **모든 위치**의 일정과 센서를 지금 상태로 적는다. forest의 것은 8개(일정 3, 센서 5. 숲·산 이전을 배포한 뒤에는 32개)이고
  배포할 때 모두 `STOPPED`여야 한다. 켜져 있는 센서 4개도 멈춘다. 멈추고, 실행이 끝나기를 기다리고, 배포 뒤 되돌리는 도구는 forest의
  `scripts/_common/dagster_quiesce.py`다. `pause`가 저장한 상태 파일의
  `instigators`를 그대로 옮겨도 된다. Manager는 forest의 것을 적힌 상태와 상관없이 `STOPPED`로 기대한다.
- 볼륨 값은 `docker volume inspect kor-travel-forest-dagster-state`와 표식 파일에서, 컨테이너 ID는
  `docker inspect -f '{{.Id}}' kor-travel-forest-dagster-code-server-1`에서 읽는다.

## 5. 지표와 경보

중앙 Prometheus가 forest 백엔드의 `/v1/ops/metrics`를 30초마다 읽고 forest의 규칙을 평가한다. 데이터셋이 45일 넘게 갱신되지 않으면
`KorTravelForestSourceStale`(주의)이 매일 요약에 실린다. 산사태 예보는 계절별 주기에 맞춘 `KorTravelForestLandslideForecastStale`(주의)이 따로 본다. 규칙의 정본은 forest 저장소의 `deploy/prometheus/alerts.yml`이고
`config/prometheus/rules/kor-travel-forest.yml`은 그 사본이다([갱신 절차](weather-alerting.md)).

**이 순서를 지킨다.** 토큰이 없거나 비어 있으면 Manager의 compose 검사가 거부하고, 앱이 준비되기 전에 수집을 켜면 `KorTravelForestScrapeDown`(위험)이 울린다.

1. 다른 앱과 겹치지 않는 난수를 만들어 forest 환경 파일의 `FOREST_METRICS_TOKEN`에 넣고 `PROMETHEUS_METRICS_ENABLED=true`로 둔다. 값은 화면이나 명령 인자에 남기지 않는다.
2. 백엔드를 `core up -d --no-build --pull never --no-deps --wait backend`로 다시 만든다(4절 3번의 준비를 한 셸). `apply-core-candidate`는 도는 컨테이너의 환경을 옮기므로
   `.env.prod`만 고치면 반영되지 않는다. 새 규칙이 보는 지표를 내는 forest도 배포한다. 토큰을 주면 200, 틀린 토큰이면 401, 토큰이 없으면 404이고,
   `forest_source_last_success_age_seconds`가 나오는지 본다.
3. 같은 값을 n150의 Manager root `.env`의 `FOREST_METRICS_TOKEN`에 넣는다. odroid에는 넣지 않는다.
4. 이 구성이 든 Manager를 설치하고 `prometheus`만 다시 만든다([적용 순서](weather-alerting.md)). 새 대상이 `up`이고 forest 경보가 없는지 본다.

plane 감시([plane-watchdog.md](plane-watchdog.md))는 등록된 위치를 스스로 찾으므로 따로 더할 것이 없다. transport 전용 항목
`analytics_refresh_lag`만 forest에 적용되지 않는다.

## 6. 공개 지도

`12407`(읽기 전용 API)과 `12408`(지도)을 컨테이너 하나(`forest-public`)가 맡는다. 앱과 다른 Compose project(`kor-travel-forest-public`)라 따로 켜고 끈다.
이미지 만들기, 설정값의 뜻, 공개하기 전에 볼 것의 정본은 forest의
[배포 런북 "공개 지도"](https://github.com/digitie/kor-travel-forest/blob/main/docs/runbooks/deployment.md#공개-지도)다. 여기에는 서버에서 하는 순서만 적는다.

**있어야 하는 것**

1. 공개 조회(`/v1/public/`)가 있는 백엔드가 떠 있고, 공개하는 자료의 첫 수집이 모두 끝났다.
2. Map 번호를 이어받았다(forest 런북 "장소 번호").
3. 관리 화면과 같은 VWorld 브라우저 키로 만든 이미지가 있다.
4. HAProxy가 `fr` → 12408, `fr-api` → 12407로 보낸다. 컨테이너가 없으면 두 도메인은 503이다.

**띄우기.** n150의 `digitie` 셸에서 한다. `SHA`는 이미지를 만든 forest 커밋이다.

```bash
PUB=/home/digitie/apps/kor-travel-forest-public
install -d -m 755 "${PUB:?}"
install -m 644 <그 커밋의 docker-compose.forest-public.yml> "${PUB:?}/docker-compose.forest-public.yml"
install -m 600 /dev/null "${PUB:?}/.env"      # 아래 네 줄을 적는다
cd "${PUB:?}"
docker compose --env-file .env -f docker-compose.forest-public.yml up -d --no-build --pull never --wait --wait-timeout 120
```

| `.env` | 값 |
|---|---|
| `FOREST_MAP_IMAGE` | `kor-travel-forest-public:rel-<커밋 앞 12자>` |
| `FOREST_MAP_WEB_ORIGIN`, `FOREST_MAP_API_ORIGIN` | 두 공개 주소. 끝에 `/`를 붙이지 않는다 |
| `FOREST_MAP_TRUSTED_PROXY` | HAProxy가 n150에 접속할 때의 주소. 도메인으로 한 번 접속한 뒤 `docker logs kor-travel-forest-forest-api-gateway-1`의 마지막 줄에서 본다 |

`.env`에는 비밀값이 없다. 관리 토큰, DB 주소, 지도 키를 넣지 않는다. 지도 키는 이미지에 들어 있다.

**확인.** 도메인 확인은 개발 PC에서 한다.

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12408/                        # 200
curl -fsS http://127.0.0.1:12407/v1/public/sources | head -c 200                          # 자료 목록
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12407/v1/admin/me               # 404
curl -fsS -o /dev/null -w '%{http_code}\n' https://<fr 도메인>/                            # 200
curl -fsS -o /dev/null -w '%{http_code}\n' https://<fr-api 도메인>/v1/public/sources       # 200
docker logs --tail 3 kor-travel-forest-public-forest-public-1                             # n150. 맨 앞 주소가 접속한 사람의 주소인가
```

- 마지막 줄의 주소가 모두 같으면 `FOREST_MAP_TRUSTED_PROXY`가 틀린 것이다. 모든 사람이 속도 제한을 함께 쓰므로 고치고 다시 띄운다.
- n150의 포트는 되는데 도메인이 503이면 HAProxy가 다른 서버나 포트를 가리키는 것이다. 소유자가 고친다.
- 휴대전화로 `fr`을 열어 지도 타일이 보이는지 본다. 타일만 비면 지도 키 없이 만든 이미지인지 먼저 본다.

**등록.** Manager root `.env`에 `KTDM_PROD_URL_FOREST_MAP`을 넣고 표식을 만든다.

```bash
k service-release adopt forest-public --confirm
k service-release verify forest-public --json
```

**감시.** 관리 화면에 한 줄로 보인다. 등록했으므로 멈추거나 없어도 줄이 남는다. 컨테이너의 상태 확인은 지도와 API gateway가 응답하는지만 본다. 자료를 읽지 못하는 것은
백엔드의 문제라 `/v1/public/sources`의 응답(503)으로 본다. 자동 알림은 없다. 알림은 5절의 지표 수집을 켤 때 함께 더한다.

**바꾸기와 되돌리기.** DB와 수집에는 영향이 없다.

| 하려는 것 | 방법 |
|---|---|
| 새 이미지로 | `.env`의 `FOREST_MAP_IMAGE`를 바꾸고 같은 `up` 명령. 그 뒤 `k service-release adopt forest-public --confirm --replace-current` |
| 직전 이미지로 | `FOREST_MAP_IMAGE`를 직전 태그로 되돌리고 같은 `up` 명령. 직전 이미지는 다음 배포가 안정될 때까지 지우지 않는다 |
| 공개를 멈추기 | `docker compose --env-file .env -f docker-compose.forest-public.yml down`. 두 도메인은 503이 된다 |
| 앱의 백엔드를 되돌리기 | 먼저 공개를 멈춘다. 이전 백엔드에는 공개 조회가 없어 지도가 비어 보인다 |

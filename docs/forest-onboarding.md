# kor-travel-forest 등록을 켜는 방법

forest 등록은 **준비했지만 꺼 뒀다.** 이 문서는 무엇이 준비돼 있고, 배포할 때 무엇을 어떤 순서로 켜는지 적는다. 배경과 소유자 결정은
[제안](proposals/2026-12-22-forest-onboarding.md)에, 포트는 [ports.md](ports.md)에 있다.

## 1. 지금 상태

`config/docker-targets.yml`의 `disabled_registrations`에 두 등록이 있다.

| 이름 | 내용 | 켜는 시점 |
|---|---|---|
| `forest` | 백엔드, 관리 웹, Dagster 코드 서버, 배포 묶음 `core`·`admin`, 운영 콘솔, 동시 실행 상한 | 숲·산 수집기가 하나 이상 동작한 뒤 첫 배포 |
| `forest-public` | 공개 gateway와 공개 웹 | 산림 화면이 준비된 뒤 |

활성 절만 읽는 곳에는 forest가 나타나지 않는다. 그래서 `ktdctl` 명령, 관리 화면, 공용 Dagster workspace, 지표 수집, 경보, 백업,
다음 n150 배포가 지금과 같다. 꺼 둔 블록에 오타가 있어도 다른 앱의 명령은 멈추지 않는다. 블록이 맞는지는 CI의
`backend/tests/test_disabled_registrations.py`가 켠 모양으로 합쳐서 확인한다.

함께 준비한 것과, 꺼져 있다는 근거는 다음과 같다.

| 준비한 것 | 위치 | 지금 영향이 없는 이유 |
|---|---|---|
| DB와 소유 역할 one-shot | compose `kor-travel-shared-db-init-forest` | profile `forest-init`. 필수 환경 변수가 없다 |
| RustFS bucket | `KOR_TRAVEL_FOREST_RUSTFS_BUCKET` | 비어 있으면 만들지 않는다 |
| Dagster gateway 추가 origin | `KOR_TRAVEL_DAGSTER_EXTRA_PUBLIC_ORIGINS` | 비어 있으면 허용 목록이 지금과 같다 |
| 백업 좌표 | `standalone_backup._ROLE_CONFIG["forest"]` | `BACKUP_ROLES`에 없다 |
| 코드 서버 상태 볼륨 정책, 배포 프로필 | `persistent_dagster_state.py`, `core_candidate_profile.py` | `service_releases`에 forest가 없어 부를 수 없다 |

gateway와 `rustfs-init`은 compose 정의에 빈 환경 변수가 하나씩 늘었다. 다음 Manager 배포에서 두 컨테이너가 한 번 다시 만들어질 수 있다.

## 2. 켜기 전에 있어야 하는 것

1. forest의 숲·산 수집기가 하나 이상 동작하고, 남은 교통 수집 스케줄은 모두 꺼져 있다. 켜져 있으면 transport와 같은 제공자를 두 번 부른다.
2. 소유자가 HAProxy 대상을 n150으로 맞췄다: `forest` → 12405, `forest-api` → 12401, `forest-dagster` → 11001, `fr` → 12408, `fr-api` → 12407.
   다섯 도메인의 DNS와 인증서는 됐다(2026-12-22). 맞게 가는지는 4절의 도메인 확인으로 본다.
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

공용 Dagster workspace에 등록된 코드 서버가 없으면 webserver의 상태 확인이 실패한다. **앱을 먼저 띄우고 Manager를 나중에 배포한다.**

1. root `.env`에 값을 넣는다: `KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD`, `KOR_TRAVEL_FOREST_RUSTFS_BUCKET`, `KTDM_PROD_URL_FOREST`,
   `KTDM_PROD_URL_FOREST_API`, `KOR_TRAVEL_DAGSTER_EXTRA_PUBLIC_ORIGINS`. transport의 비밀값을 복사하지 않는다(예외는 5의 관리자 비밀번호 하나).
2. DB와 역할을 만든다. 다시 돌리면 비밀번호가 입력한 값으로 바뀐다.

   ```bash
   sed -n 's/^KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD=//p' .env | tail -n 1 |
     docker compose run --rm --no-deps -T kor-travel-shared-db-init-forest
   ```

3. `rustfs-init`으로 bucket을 만들고, 볼륨 `kor-travel-forest-dagster-state`를 만든다.
4. forest 저장소의 절차로 `/home/digitie/apps/kor-travel-forest`에 배포 사본과 `.env.prod`(0600)를 두고 migration을 한다. 이미지를
   불러올 때 속도를 제한한다(2026-12-18에 디스크 부하가 90%를 넘었다).
5. **관리 웹을 처음 띄우기 전에** 비밀번호 해시와 저장소를 준비한다. 평문으로 띄우는 단계는 없다.

   먼저 **소유자가 직접** 개발 PC의 WSL에서 한 번 실행한다. Forest의 첫 비밀번호를 Transport 관리 화면과 같게 한다(소유자 결정 2026-12-22).

   ```bash
   python3 scripts/copy-transport-password-to-forest.py odroid n150
   ```

   - 두 인자는 Transport 서버와 Forest 서버의 ssh 이름이다.
   - odroid에서 지금 통하는 비밀번호를 해시로 바꿔 n150의 `.env.prod`(권한 600)의 `FOREST_UI_PASSWORD`에만 쓴다. 평문은 odroid를 떠나지 않고, 값과
     해시는 화면, 명령 인자, 로그, 셸 기록에 남지 않는다. Transport에서 비밀번호 변경을 켰거나 화면에서 바꾼 뒤에도 지금 비밀번호를 가져온다.
   - 성공하면 `…에 FOREST_UI_PASSWORD를 넣었다`만 나온다. 값이 이미 있거나, 파일이 없거나, 권한이 600이 아니면 바꾸지 않고 멈춘다.
   - 한 번만 맞춘다. 나중에 한쪽 비밀번호를 바꿔도 다른 쪽은 그대로다.

   그 다음 n150에서 저장소를 준비한다. 해시가 이미 있으므로 비밀번호를 묻지 않는다. 등록이 꺼져 있어도 이 명령은 돈다.

   ```bash
   k() { sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl "$@"; }
   k ui-password prepare forest --image <관리 웹 이미지 ID> --confirm
   k ui-password enable forest --image <같은 이미지 ID> --confirm
   docker compose --project-name kor-travel-forest --env-file .env.prod -f docker-compose.forest-admin.yml config --format json |
     k ui-password gate forest --image <같은 이미지 ID>
   ```

   마지막 명령이 0이 아니면 관리 웹을 띄우지 않는다. 0이면 첫 기동을 하고 로그인과 버전 0을 확인한다([ui-password.md](ui-password.md) §3.7).
6. 3절의 PR이 들어간 Manager를 배포한다. 그 뒤부터 `ktdctl service-release forest …`로 바꾼다.
7. 확인한다: `ktdctl targets validate --check-coordinates`, `ktdctl ops-monitor provision --target forest`, 공용 Dagster의
   `kor-travel-forest` 위치, `https://forest-dagster.digitie.mywire.org`에서 실행 요청이 403이 아닌지, 백업 한 번과 복원 시험.
8. **도메인 확인.** 다섯 도메인이 각각 forest의 맞는 포트로 가는지 본다. 도메인으로 받은 값과 n150의 포트에서 바로 받은 값이 같아야 한다.
   개발 PC의 WSL에서 실행한다.

   ```bash
   t() { grep -oiE '<title>[^<]*|"release_sha":"[^"]*"' | head -n 1; }
   check() {
     printf '%s\n  도메인: %s\n  포트:   %s\n' "$1" "$(curl -sSL --max-time 15 "https://$1.digitie.mywire.org$3" 2>&1 | t)" \
       "$(ssh -n n150 "curl -sSL --max-time 15 http://127.0.0.1:$2$3" 2>&1 | t)"
   }
   check forest 12405 /login
   check forest-api 12401 /health
   check fr 12408 /
   check fr-api 12407 /health
   curl -sSI --max-time 15 https://forest-dagster.digitie.mywire.org/ | grep -iE '^HTTP|www-authenticate'
   ```

   | 도메인 | 포트 | 맞으면 |
   |---|---:|---|
   | `forest` | 12405 | 제목이 `kor-travel-forest admin`. `kor-travel-transport admin`이면 HAProxy가 아직 transport를 가리킨다 |
   | `forest-api` | 12401 | `release_sha`가 배포한 forest 커밋이다. API는 화면 제목이 없다 |
   | `forest-dagster` | 11001 | 401과 `kor-travel shared Dagster`. 로그인하면 제목이 Dagster이고 `kor-travel-forest` 위치가 보인다 |
   | `fr` | 12408 | 두 줄의 제목이 같다. 공개 웹을 띄우기 전(6절)에는 503이 맞다 |
   | `fr-api` | 12407 | 두 줄의 `release_sha`가 같다. 공개 gateway를 띄우기 전에는 503이 맞다 |

   두 줄이 모두 비어 있으면 확인한 것이 아니다. 앱이 떠 있는지 먼저 본다. 2026-12-22에는 다섯 도메인 모두 503이었다(forest가 아직 없다).
   공개 웹을 띄운 날 `fr`과 `fr-api`를 다시 확인한다.

되돌리기: 스케줄을 끄고, 3절의 PR을 되돌린 Manager를 배포한 뒤, 앱 컨테이너를 내린다. 순서를 바꾸면 workspace에 없는 코드 서버가 남는다.

## 5. 지표와 경보

앱이 며칠 안정된 뒤 따로 켠다. 대상이 없는데 수집을 켜면 `up == 0` 경보가 울린다.

1. 앱의 `FOREST_METRICS_TOKEN`과 Manager root `.env`에 같은 값을 넣는다. 다른 앱의 토큰과 달라야 한다.
2. `services/prometheus_stage.py`의 `TARGETS`·`CREDENTIALS`와 CI의 가짜 secret 목록에 forest를 더하고, 컨테이너의 `metrics_enabled`를 켠다.
3. 규칙은 forest 저장소의 `deploy/prometheus/alerts.yml`에서 가져온다. **지금 그 파일에는 없는 지표를 보는 유가 규칙이 남아 있다.** forest에서 먼저 지운다.

plane 감시([plane-watchdog.md](plane-watchdog.md))는 등록된 위치를 스스로 찾으므로 따로 더할 것이 없다. transport 전용 항목
`analytics_refresh_lag`만 forest에 적용되지 않는다.

## 6. 공개 웹

`disabled_registrations.forest-public`도 3절과 같은 방법으로 옮긴다. 배포 디렉터리는 `/home/digitie/apps/kor-travel-forest-public`으로
적어 두었다. forest 저장소에 정해진 값이 없어 transport의 관례를 따른 것이므로 켤 때 다시 확인한다.

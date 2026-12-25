# 관리 화면 비밀번호 저장소

앱 관리 화면의 "비밀번호 변경"은 바꾼 비밀번호의 해시를 앱 전용 SQLite 파일(저장소)에 둔다. 이 문서는 저장소를 켜고, 배포와 되돌리기에서
지키고, 백업하는 방법의 정본이다. 대상은 Map·Concierge(n150), Geo·Weather·Transport(odroid), Forest(n150, 첫 배포부터 켬)이다.

- 켜도 현재 비밀번호는 바뀌지 않는다. 바꾸는 것은 사람이 화면에서 한다.
- **첫 변경 뒤에는 저장소가 유일한 비밀번호다.** 경로나 볼륨이 빠진 채 배포하면 앱은 환경 변수의 처음 해시로 로그인을 받는다. 폐기한
  비밀번호가 다시 통한다. 아래 관문과 `retire-initial`이 이것을 막는다.
- 비밀번호와 해시는 명령 인자, 출력, 로그, 기록에 남기지 않는다.

명령의 `ktdctl`은 두 호스트 모두 `sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl`이다. 셸에서 한 번 정한다.

```bash
k() { sudo -n /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl "$@"; }
```

## 1. 구조

볼륨과 경로 변수는 선택 override가 아니라 정식 배포 구성에 있다. 볼륨은 늘 붙는다. 경로 변수는 **값 없는 선언**(`KEY:`)이라 배포 env
파일에 줄이 있을 때만 컨테이너에 들어간다. 그래서 앱을 하나씩 켤 수 있고, 켜지 않은 앱은 전과 같이 로그인한다.

| 앱 | 서비스 | 구성 파일 | 배포 env 파일 | 경로 변수 | 볼륨 |
|---|---|---|---|---|---|
| map | `kor-travel-map-ui` | Manager `docker-compose.yml` | Manager root `.env` | `KOR_TRAVEL_MAP_UI_PASSWORD_DB` | `kor-travel-docker-manager_kor-travel-map-ui-auth` |
| concierge | `kor-travel-concierge-ui` | 같음 | 같음 | `KTC_UI_PASSWORD_DB` | `kor-travel-docker-manager_kor-travel-concierge-ui-auth` |
| geo | `kor-travel-geo-ui` | `/opt/kor-travel-odroid/compose.yml` | `/opt/kor-travel-odroid/geo-ui.env` | `KTG_UI_PASSWORD_DB` | `kor-travel-odroid_kor-travel-geo-ui-auth` |
| weather | `kor-travel-weather-web` | 같음 | `/opt/kor-travel-odroid/.env` | `WEATHER_UI_PASSWORD_DB` | `kor-travel-odroid_kor-travel-weather-ui-auth` |
| transport | `transport-admin-web` | Transport `docker-compose.transport-admin.yml` | Transport `.env.prod` | `TRANSPORT_UI_PASSWORD_DB` | `kor-travel-transport_kor-travel-transport-ui-auth` |
| forest | `forest-admin-web` | Forest `docker-compose.forest-admin.yml` | Forest `.env.prod` | `FOREST_UI_PASSWORD_DB`(compose에 고정) | `kor-travel-forest_kor-travel-forest-ui-auth` |
| pinvi | `pinvi-web` | Manager `docker-compose.yml` | Manager root `.env` | `PINVI_ADMIN_UI_PASSWORD_DB` | `kor-travel-docker-manager_kor-travel-pinvi-ui-auth` |

경로 값은 `/var/lib/kor-travel/<앱>-ui/auth/password.sqlite`이고 Geo만 `/var/lib/ktg-ui-auth/private/password.sqlite`다. 앱의 정본 표는
`services/ui_password_rotation.py`의 `APPS`다.

**관문.** 켠 앱은 이 호스트의 `/var/lib/kor-travel-docker-manager-public/ui-password/<앱>.json`에 적힌다(비밀 없음). Manager가 compose로
컨테이너를 만드는 모든 경로(`service-release`, `activate-concierge`, `rebuild-pinned`, 후보 배포, 되돌리기)는 컨테이너를 멈추기 전에 다음을 본다.
Transport와 Forest의 배포 스크립트, 손으로 돌리는 compose는 `ui-password gate`로 같은 것을 본다. 하나라도 어긋나면 배포를 시작하지 않는다.

- 켠 앱인데 경로 변수가 없음, 경로가 다름, 볼륨이 없음, 읽기 전용, 켤 때와 다른 볼륨
- 저장소 파일이 없음, 손상됨, 권한이나 소유자가 다름, 계정이 다름
- 새로 띄울 이미지에 비밀번호 변경 기능이 없음(옛 이미지로 되돌리기)
- 아직 바꾸지 않았는데(버전 0) 해시가 없어 아무도 로그인할 수 없음
- 경로 변수는 있는데 켠 기록이 없음(켜는 중에 끊김)
- 껐거나 경로가 빠졌는데 볼륨에 이미 바꾼 비밀번호(버전 1 이상)가 있음
- PinVi: 이 저장소를 쓰는 이미지인데 아직 켜지 않음. 사용자 화면도 같은 컨테이너라 **거절하면 PinVi 웹 전체의 배포가 멈춘다**

**이전 배포 스크립트 막기.** Transport와 Forest의 스크립트는 파일을 바꾸기 전에 `service-release verify <앱>`을 부른다. 켠 앱에서 이 명령은
`--ui-password-gated`가 없으면 2로 끝난다. 켠 기록이 사라졌어도 배포 env 파일에 경로 변수가 있으면 켠 앱으로 본다. 관문을 부르는 스크립트만 이 옵션을
붙이므로, 관문이 생기기 전 커밋으로는 배포가 시작되지 않는다. 손으로 확인할 때도 붙인다.

`verify`도 부르지 않는 아주 오래된 커밋은 이 방법으로 막지 못한다. 그래서 비밀번호를 바꾼 날 `retire-initial`과 재생성까지 끝낸다(3.8의 5). 그 뒤에는
그런 커밋이 배포돼도 옛 비밀번호가 통하지 않는다.

**계정이 여럿인 저장소.** 새 관리 화면은 같은 파일에 관리자 계정을 더 둔다(common `docs/architecture/admin-accounts.md`). 위 검사는 그대로 맞는다.
관문을 지난 구성은 앱의 계정 목록이 `ready`다. `read_only`나 `unconfigured`가 되는 경우(쓸 수 없는 저장소, 빠진 경로)를 관문이 먼저 거절하기 때문이다.
배포한 뒤 계정 화면이 읽기 전용이나 "저장소를 켜야 함"으로 보이면 실패로 보고 되돌린다.

사라진 저장소를 자동으로 만들지 않는다. `prepare`도 켠 적이 있으면 멈춘다. 백업에서 복원하거나, 백업이 없으면 비밀번호를 새로 정한다(5절).

## 2. 명령

`--confirm`이 필요한 명령은 Manager 배포 잠금 안에서 돈다. 실행 중인 컨테이너를 바꾸는 명령은 없다.

| 명령 | 하는 일 |
|---|---|
| `k ui-password status` | 앱마다 가용 여부, 로그인 방식, 할 일. 0 정상·꺼짐, 1 설정 확인 필요, 2 확인 불가. 운영 화면 "사전 점검"과 같은 내용 |
| `k ui-password prepare <앱> --confirm` | 지금 다시 만들 수 있는 상태인지 먼저 보고, 아니면 아무것도 바꾸지 않고 멈춘다. 평문이면 같은 비밀번호의 PBKDF2 해시를 만들어 env 파일에 넣고, 볼륨과 저장소를 만들고 확인한다. 다시 돌려도 있는 해시와 저장소는 그대로다 |
| `k ui-password enable <앱> --confirm` | 저장소를 확인하고 env 파일에 경로를 넣고 기록한다. 다음 재생성부터 켜진다 |
| `k ui-password disable <앱> --confirm` | 버전 0이고 더한 계정이 없을 때만 끈다 |
| `k ui-password retire-initial <앱> --confirm` | 버전 1 이상일 때 env의 처음 해시를 아무도 모르는 값의 해시로 바꾼다 |
| `k ui-password backup --keep N` | 켠 앱의 저장소를 `$KTDM_BACKUP_ROOT/ui_password`에 뜬다 |
| `k ui-password restore <앱> --from <파일> --confirm` | 멈춘 앱의 저장소를 백업으로 되돌리고 모든 로그인을 끝낸다. 백업을 먼저 검사하고, 쓸 수 없으면 지금 저장소를 그대로 둔다 |
| `k ui-password reset <앱> --confirm` | 비밀번호를 잊었거나 첫 계정으로 들어갈 수 없을 때. 멈춘 앱의 새 비밀번호를 터미널에서 묻고 저장소의 첫 계정만 되살린다. 쓸 수 있는 저장소가 없을 때만 처음 해시와 저장소를 새로 만든다(버전 0) |
| `k ui-password forget-previous pinvi --confirm` | 켤 때 돌던 이전 이미지로 되돌리는 것을 막는다(3.7) |
| `k pinvi-pair rollback-pinvi --confirm` | 재구축한 PinVi를 바로 앞 이미지로 되돌린다. `--dry-run`은 되돌릴 수 있는지만 본다(3.7) |
| `… config --format json \| k ui-password gate <앱>` | Manager 밖의 compose 배포가 부르는 관문. 0 통과, 1 거부, 2 확인 불가 |

Weather의 `WEATHER_UI_PASSWORD`는 Dagster도 쓰므로 지우지 않는다. `prepare`는 `WEATHER_WEB_UI_PASSWORD=`(빈 값)를 더해 웹 컨테이너에서만 평문을 비운다.

## 3. 켜는 순서

2026-12-22에 다섯 앱의 배포 이미지에 모두 기능이 있는 것을 확인했다. **앱을 새로 빌드하지 않아도 된다.** 로그인 값이 해시가 아니면 `prepare`가 같은
비밀번호의 해시로 바꾼다. 앱마다 무엇이 필요한지는 그 서버의 `k ui-password status`가 보인다.

한 앱씩 한다. 멈추는 것은 관리 화면 컨테이너 하나이고 재생성 동안만이다(6절에 측정값). Concierge만 API·MCP·Dagster code-server도 함께
다시 만들어지므로 실행 중인 작업이 없을 때 한다. 수집, 공개 API, 다른 앱은 멈추지 않는다.

**0. 새 Manager를 두 호스트에 먼저 설치한다**([prod-deployment.md](prod-deployment.md) §2). 옛 Manager는 컨테이너에 값 없이 남은 경로 변수를 읽지
못한다. Transport의 새 compose를 먼저 배포하면 그 배포는 끝나지만, 다음에 Manager로 관리 웹을 바꾸는 일(`apply-component-ui`)이 막힌다. 설치 뒤
`k ui-password status`가 다섯 앱을 꺼짐으로 보이는지 본다. 설치만으로 다시 만들어지는 컨테이너는 없다.

**1. 바꾸기 전에 `resolve`가 통과하는지 본다.** 각 절의 첫 명령이다. 표식과 실행 이미지가 다르거나 구성이 어긋나면 재생성이 막힌다. `prepare`와
`enable`도 같은 것을 먼저 보고, 어긋나면 아무것도 바꾸지 않고 멈춘다. Concierge는 표식이 없어 `activate-concierge`가 스스로 확인한다.

### 3.1 Weather (odroid)

```bash
cd /opt/kor-travel-odroid
sudo cp -p compose.yml "compose.yml.before-ui-password"
sudo patch --dry-run -p1 < /opt/kor-travel-docker-manager/deploy/ui-password/odroid-host-compose.weather.patch
sudo patch -p1 < /opt/kor-travel-docker-manager/deploy/ui-password/odroid-host-compose.weather.patch
k service-release resolve weather --group main --only kor-travel-weather-web --json
k ui-password prepare weather --confirm
k ui-password enable weather --confirm
k service-release recreate weather --group main --only kor-travel-weather-web --confirm --wait-timeout 180 --json
```

patch와 재생성 사이에 다른 Weather 배포를 끼우지 않는다. `--dry-run`이 어긋나면 `compose.yml`이 바뀐 것이다. 멈추고 patch를 다시 만든다.
`resolve`가 막히면 `compose.yml.before-ui-password`로 되돌리고 원인을 먼저 고친다.

### 3.2 Transport (odroid)

먼저 kor-travel-transport PR #462를 병합하고 관리 웹을 한 번 배포한다. 이때는 꺼진 상태 그대로다. **켠 뒤에는 #462보다 앞선 커밋을 배포하지 않는다**(1절).
그 다음:

```bash
k service-release resolve transport --group admin --only transport-admin-web --json
k ui-password prepare transport --confirm
k ui-password enable transport --confirm
k service-release recreate transport --group admin --only transport-admin-web --confirm --wait-timeout 180 --json
```

### 3.3 Map (n150)

**표식을 먼저 맞춘다.** Map과 PinVi는 같은 compose 프로젝트라 `resolve`가 두 앱의 표식을 함께 본다. 다른 배포로 이미지가 바뀐 뒤 표식을 새로 등록하지
않았으면 둘 다 막힌다. 표식을 실행 이미지에 맞추는 것이므로, 지금 도는 것이 검증된 배포인지 먼저 확인한다.

```bash
k service-release verify map --json      # expected는 표식, actual은 실행 이미지
k service-release verify pinvi --json
k pin show | head -3                     # 배포 기록의 Map·PinVi 커밋
for c in kor-travel-map-ui-latest pinvi-web-latest pinvi-api-latest pinvi-dagster-code-server-latest; do
  docker inspect -f '{{.Name}} {{.State.Health.Status}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$c"
done
```

네 컨테이너가 모두 healthy이고 커밋이 배포 기록과 같으면 등록한다. 다르면 등록하지 않고 그 배포부터 확인한다. 등록은 컨테이너를 바꾸지 않는다.

```bash
k service-release adopt map --replace-current --confirm --json
k service-release adopt pinvi --replace-current --confirm --json
k service-release resolve map --group ui --only kor-travel-map-ui --json
```

마지막 명령이 0으로 끝나야 다음으로 간다. Map 이미지에는 저장소를 만드는 공용 모듈이 없다. 같은 호스트의 Concierge 이미지를 준비에만 빌려 쓴다.

```bash
k ui-password prepare map --module-image "$(docker inspect -f '{{.Image}}' kor-travel-concierge-ui-latest)" --confirm
k ui-password enable map --confirm
k service-release recreate map --group ui --only kor-travel-map-ui --confirm --wait-timeout 180 --json
```

### 3.4 Concierge (n150)

```bash
k ui-password prepare concierge --confirm
k ui-password enable concierge --confirm
k compose-boundary activate-concierge --confirm
```

### 3.5 Geo (odroid)

`odroid-host-compose.geo.patch`를 3.1과 같은 방법으로 적용한 뒤:

```bash
k service-release resolve geo --group main --only kor-travel-geo-ui --json
k ui-password prepare geo --confirm
k ui-password enable geo --confirm
k service-release recreate geo --group main --only kor-travel-geo-ui --confirm --wait-timeout 180 --json
```

### 3.6 Forest (n150, 첫 배포)

평문으로 띄우는 단계를 두지 않는다. 순서는 [forest-onboarding.md](forest-onboarding.md) §4에 있다. 컨테이너가 아직 없으므로 이미지를
지정한다. `FOREST_UI_PASSWORD`가 비어 있으면 터미널에서 첫 비밀번호를 두 번 묻는다(화면에 보이지 않는다). 12자 이상이어야 한다.

```bash
k ui-password prepare forest --image <배포할 관리 웹 이미지 ID> --confirm
k ui-password enable forest --image <같은 이미지 ID> --confirm
```

### 3.7 PinVi (n150, 관리자 로그인을 나눌 때)

PinVi의 새 웹 이미지는 이 저장소로 관리자를 확인한다. 그 이미지를 배포하기 **전에** 아래를 마친다. 첫 비밀번호와 아이디는 Map의 것을 서버 안에서 복사한다.

**표식부터 맞춘다**(3.3의 확인과 `adopt map`, `adopt pinvi`). 재구축은 표식을 새로 쓰지 않으므로, 앞서 Map을 재구축했으면 `prepare`가 거절한다. PinVi를 재구축한 뒤에도 한 번 더 맞춘다.

```bash
cd /opt/kor-travel-docker-manager
sudo python3 -I scripts/seed-admin-password.py map pinvi     # 해시와 아이디만 옮긴다. 이미 있으면 바꾸지 않고 끝난다
# root .env에 아래 표의 값을 넣는다
k ui-password prepare pinvi --image <새 웹 이미지 ID> --module-image "$(docker inspect -f '{{.Image}}' kor-travel-concierge-ui-latest)" --confirm
k ui-password enable pinvi --image <새 웹 이미지 ID> --confirm
```

`seed-admin-password.py`는 배포나 다른 Manager 명령이 도는 동안 시작하지 않는다. `prepare`는 아이디가 env 파일과 실행 중인 컨테이너에서 다르면 아무것도
만들지 않고 멈춘다. 맞는 값을 env 파일에 두고 관리 화면을 다시 만든 뒤 한다. PinVi는 `k service-release recreate pinvi --group ui --only pinvi-web --confirm --wait-timeout 180 --json`이다.

| root `.env`의 이름 | 값 |
|---|---|
| `PINVI_ADMIN_UI_SESSION_SECRET` | 32자 이상의 새 난수(`openssl rand -hex 32`). 다른 앱의 값을 쓰지 않는다 |
| `PINVI_ADMIN_PROXY_SECRET` | 32자 이상의 새 난수. 위의 값과 다르다. API와 웹이 함께 받으므로 바꾸면 둘을 다시 만든다 |
| `PINVI_ADMIN_UI_PUBLIC_ORIGINS` | 관리 화면을 여는 공개 주소. `https://`부터 적고 끝에 `/`를 붙이지 않는다. 여럿이면 쉼표로 나눈다 |
| `PINVI_ADMIN_UI_TRUSTED_PROXY_HOPS` | 비워 둔다. 켜는 기준은 [docker-management.md](docker-management.md)의 "관리 화면의 프록시 단 수"다 |

두 비밀은 비어 있거나 형식이 틀리면 배포를 시작하지 않는다(빈 값은 새 웹 이미지일 때만 막는다). 비밀이 틀려도 PinVi API는 뜨고 관리 기능만 닫힌다.

**배포는 재구축으로 한다**(`pinvi-pair rebuild-pinned`, [docker-management.md §7.7](docker-management.md)). 새 PinVi는 DB도 바꾸므로 이미지만 바꾸는
`apply-core-candidate pinvi`로는 배포하지 않는다. 재구축이 새 환경 변수와 볼륨도 함께 넣는다.

**재구축은 되돌릴 수 있는지 먼저 본다.** 새 API 이미지는 되돌아갈 수 있는 이전 커밋을 라벨로 선언한다. 떠 있는 PinVi가 그 커밋이 아니면
재구축은 아무것도 바꾸지 않고 멈춘다(`pinvi_rollback_check`). 라벨이나 떠 있는 컨테이너를 읽지 못해도 멈춘다.
같은 PinVi를 다시 재구축할 때는 떠 있는 것이 그 버전이나 바로 앞 버전이면 지나가고, `apply-core-candidate`로 올린 다른 버전이면 멈춘다. 끝나지 않은
배포를 같은 버전으로 다시 할 때는 멈추지 않는다. 배포하기 전에 두 값이 같은지 직접 볼 수도 있다.

```bash
docker image inspect -f '{{index .Config.Labels "io.kor-travel-pinvi.rollback-revision"}}' <새 API 이미지 ID>
docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' pinvi-api-latest pinvi-web-latest pinvi-dagster-code-server-latest | sort -u
```

| 멈췄을 때 | 할 일 |
|---|---|
| 떠 있는 것이 선언한 버전보다 앞이거나 다른 버전이다 | 선언한 버전을 먼저 배포하거나, 지금 떠 있는 커밋을 라벨에 적은 이미지를 다시 만든다 |
| `apply-core-candidate`로 다른 버전을 올린 뒤다 | 그 버전을 고정(pin)해 재구축한다. 고정한 버전으로 돌아가려면 아래 옵션을 쓴다. API와 ETL만 바꾸는 명령이라 웹은 이전 커밋이고, 그 버전을 선언한 새 이미지도 멈춘다 |
| 앞선 배포가 중간에 실패해 두 버전이 섞여 있다 | 되돌릴 수 있으면 `rollback-pinvi`부터 한다. 아니면 아래 옵션을 쓴다 |
| 라벨이나 컨테이너를 읽지 못했다(`cannot tell …`) | 문구에 나온 이미지와 docker를 확인하고 같은 명령을 다시 돌린다. 옵션으로 넘기지 않는다. 다만 되돌리기 기록이 깨졌다면(`rollback record`) 다시 돌려도 멈추므로 아래 옵션을 쓴다 |
| 라벨이 커밋 40자가 아니다(`not a full commit`) | PinVi 이미지를 다시 만든다 |
| 급해서 되돌릴 길 없이 배포한다 | `--accept-no-rollback "사유"`를 붙인다. launcher도 `--prebuilt-only` 뒤에 받는다. 새 버전이면 `rollback-pinvi`로 되돌릴 수 없다. 그 배포가 중간에 실패해 다시 할 때도 붙인다 |

옵션을 써서 배포하기로 한 결정은 state root의 `pinvi-no-rollback.jsonl`에 시각, 사유, 다른 점, 새 커밋으로 한 줄씩 쌓인다. 실제로 필요했을 때만 남고, 남기지 못하면 배포하지 않는다. 사유는 그대로 남으니 비밀을 적지 않는다.
라벨이 없는 이미지, `--restart`, PinVi 컨테이너가 하나도 없는 호스트는 멈추지 않는다. `apply-core-candidate pinvi`는 DB를 바꾸지 않고 이전 이미지로 돌아갈 때도 쓰므로 라벨을 보지 않는다.

**재구축의 확인.** 비밀번호는 쓰지 않는다. 일반 사용자 쪽은 로그인 화면이 열리는지와 틀린 로그인 한 번이 거절되는지만 본다. API 이미지에 읽기 명령(`pinvi-deploy-check`)이 있으면 컨테이너 안에서 그 명령으로 Map 연결을 보고,
로그인 화면과 저장소, API와 웹의 비밀은 로그인하지 않고 본다. 명령이 없는 이미지는 `KTDM_C6C_PINVI_ADMIN_EMAIL`과 `KTDM_C6C_PINVI_ADMIN_PASSWORD`로
로그인해 확인한다. 새 이미지의 준비 명령도 이 둘의 형식을 검사하므로 지우지 않는다.

| 결과 | 뜻과 할 일 |
|---|---|
| 재구축 실패, `PinVi deploy check failed` | PinVi가 Map을 읽지 못한다. 연결, 토큰, 응답 모양 가운데 무엇인지 문구에 나온다 |
| 재구축 실패, `could not run` | 명령이 있는데 실행되지 않았다. 옛 방식으로 넘어가지 않는다. 이미지를 본다 |
| 재구축 성공, 종료 코드 3, 맨 앞에 "바로 확인" | 틀린 로그인이 통과했다. 그 화면을 닫고 원인을 찾는다. 배포는 끝났고 기록도 남았다 |
| 재구축 성공, 경고 "일반 사용자 로그인을 확인해야 함" | 문구가 가리킨 화면이나 응답을 본다. "확인하지 못했다"면 틀렸다는 뜻이 아니다. 직접 열어 본다 |
| 재구축 성공, 경고 "관리자 로그인을 확인해야 함" | 문구가 가리킨 설정을 고치고 `k service-release recreate pinvi`로 `--group core --only pinvi-api`, `--group ui --only pinvi-web`을 차례로 다시 만든다 |
| 재구축 실패, 단계 `pinvi_rollback_check` | 새 이미지가 선언한 이전 버전이 떠 있지 않거나, 그것을 확인하지 못했다. 아무것도 바뀌지 않았다. 위 표를 본다 |
| 경고 `cannot be undone with rollback-pinvi` | 배포는 됐지만 되돌릴 이미지를 남기지 못했다. 이유가 함께 나온다 |
| 경고 `the way back to PinVi … is gone` | 앞서 실패한 배포의 이전 이미지로 돌아갈 길이 없어졌다 |

재구축을 부르는 스크립트는 종료 코드 3을 실패로 다루지 않는다. 배포는 끝났으므로 다시 돌리지 말고 경고를 읽는다.

로그인 확인은 서비스가 뜬 뒤에 하므로 무엇이 나와도 컨테이너를 멈추지 않는다.

확인할 때마다 로그인 기록에 `deploy-check`라는 없는 아이디의 실패가 한 건 남는다. 실제로 로그인되는지는 배포한 뒤 소유자가 한 번 본다.

- **재구축을 되돌리기.** 바로 앞에 떠 있던 이미지로 API, 웹, ETL을 한 번에 되돌린다. DB는 그대로 둔다.

  ```bash
  k pinvi-pair rollback-pinvi --dry-run
  k pinvi-pair rollback-pinvi --confirm
  k service-release adopt pinvi --confirm --replace-current     # 표식을 실행 이미지에 맞춘다
  ```

  재구축이 이전 이미지를 남겼고, 새 이미지가 그 버전과 DB를 함께 쓸 수 있다고 선언했을 때만 한다. 선언은 PinVi가 이전 코드를 새 DB에서 시험한 뒤
  API 이미지에 적는다. 그 밖에는 바꾸기 전에 거절하고 이유를 알린다. 되돌린 뒤 재구축을 다시 하면 새 이미지가 올라간다. 원인을 고치기 전에는 하지 않는다.
  - **되돌린 뒤에는 PinVi가 Map을 읽는지 직접 본다.** 이전 이미지에는 읽기 명령이 없어 Manager가 확인하지 못한다. PinVi에서 장소를 검색하고 하나를 연다.
  - 재구축이 도중에 실패한 뒤에도 쓸 수 있다. 그때 멈춰 있는 Map은 이번 배포의 이미지면 함께 띄운다. **Map이 새 이미지로 뜨기 전에 실패했으면
    거절한다.** Map의 DB가 이미 바뀌었을 수 있기 때문이다. 이때는 원인을 고치고 재구축한다.
  - 두 버전이 이어서 실패했고 두 번째가 PinVi를 바꾸기 전에 멈췄으면 거절한다. 떠 있는 것이 첫 번째 버전이기 때문이다. 다음 재구축이 성공하면 다시
    되돌릴 수 있다.
  - 실패한 배포 다음에 고친 버전을 배포하면, 그 이미지가 같은 이전 버전을 선언했을 때 되돌릴 이미지가 그대로 남는다. 다른 버전을 선언했으면 멈추고,
    선언이 없거나 `--accept-no-rollback`을 썼으면 이전 이미지로 돌아갈 길이 없어진다. 이때 재구축이 무엇을 잃는지 경고한다.
- **이미지 허용.** `enable`은 그때 돌던 이미지의 ID를 켠 기록에 남긴다. 그 이미지로만 되돌릴 수 있고, 변경 기능이 없는 다른 이미지는 관문이 거절한다. 되돌릴 때도
  저장소와 볼륨은 똑같이 검사한다.
- **이전 이미지로는 관리자가 들어갈 수 없게 되기 전에** `forget-previous pinvi`를 한다. 순서는 새 계정으로 로그인 확인, `forget-previous`, PinVi 일반
  계정의 관리자 권한 빼기다. 그 뒤로는 변경 기능이 있는 이미지만 배포할 수 있고, 다시 켜도 허용은
  되살아나지 않는다.
- 복사는 한 번뿐이다. 그 뒤 한쪽에서 바꾼 비밀번호는 다른 쪽에 가지 않는다.
- PinVi는 끌 수 없다(`disable` 거부).

### 3.8 앱마다 확인

1. `k ui-password status`가 "켜짐"이다.
2. **지금 쓰는 비밀번호**로 로그인된다. 설정의 비밀번호 화면이 열리고 버전이 0이다.
3. 5절의 cron 명령을 `digitie`로 한 번 손으로 돌려 백업을 뜬다. 로그의 버전이 0이다.

여기까지가 켜기다. 비밀번호를 바꾸는 것은 소유자가 정한 때에 화면에서 한다. 바꾼 뒤에는 **바로 이어서** 한다. 5를 마치기 전에는 처음 비밀번호의
해시가 env 파일에 남아 있다.

4. 새 비밀번호로 로그인되고 옛 비밀번호가 401인지 본다.
5. `k ui-password retire-initial <앱> --confirm`, 3절의 재생성 명령을 한 번 더, 4를 다시 확인한다.
6. 백업을 새로 뜬다. 원격 보관을 쓰면 `offbox-sync`를 한 번 돌려 새 백업이 옮겨진 것을 본다.
7. **옛 비밀번호가 남은 사본을 정리한다.** 아래 두 가지다.
8. 그 앱의 실운영 시험이 로그인에 쓰는 값도 바꾼다. Transport는 GitHub Actions secret `TRANSPORT_ADMIN_E2E_PASSWORD`다. 이 값은 언제나 **지금 로그인되는
   비밀번호**여야 하고 env 파일의 값과는 관계가 없다.

**env 파일의 사본.** 손으로 뜬 사본과 이전 Manager 릴리스 폴더에는 처음 비밀번호나 그 해시가 남는다. `KEY`는 1절 표의 env 파일에서 `retire-initial`이
바꾼 이름이다. 파일 이름만 나오고 값은 나오지 않는다.

```bash
KEY=<로그인 값의 변수 이름>
sudo grep -rlsE --include='*env*' "^(export )?$KEY=." /opt /home/digitie/apps /home/digitie/backups /mnt/media/kor-travel 2>/dev/null
```

- 지금 쓰는 배포 env 파일은 그대로 둔다. 나머지 가운데 되돌리기에 필요 없는 것은 지운다.
- 다른 값 때문에 남겨야 하면 그 줄만 비운다: `sudo sed -i -E "s/^((export )?$KEY)=.*/\1=/" <사본>`
- 이전 Manager 릴리스 폴더의 `.env`는 되돌릴 때 쓰므로 지우지 않고 그 줄을 지금 `.env`와 같게 맞춘다.
- Weather는 `WEATHER_UI_PASSWORD`(평문)와 `WEATHER_UI_PASSWORD_HASH`를 둘 다 찾는다. 지금 env 파일의 평문은 Dagster가 쓰므로 남긴다.
- 개발 PC나 다른 서버로 옮겨 둔 사본도 같은 방법으로 본다.

**저장소 백업.** 변경 전에 뜬 `<앱>-*.sqlite`와 `.json`은 옛 비밀번호를 되살린다. 새 백업을 확인한 뒤 지운다. 원격 보관본은 로컬에서 지워도 남으므로
(`offbox-sync`는 지우지 않는다) 원격의 `ui_password/`에서도 같은 파일을 지운다. 버전은 `.json`에 있다.

### 3.9 PinVi 관리 화면을 다른 주소로 나누기 (n150, 선택)

기본은 나누지 않은 상태다. `pinvi-web` 하나가 사용자 화면과 관리 화면을 함께 연다. 나누면 같은 이미지로 컨테이너를 하나 더 띄운다. 공개 웹에는
관리 비밀도 저장소도 남지 않는다. 새 주소와 앞단 프록시를 준비하고 소유자가 시작을 정한 뒤에만 한다.

| root `.env` | 나누기 전 | 나눈 뒤 |
|---|---|---|
| `PINVI_WEB_SURFACE` | 빈 값 | `public` |
| `PINVI_WEB_ADMIN_VALUES` | 줄이 없음 | 줄은 있고 값은 빈 `PINVI_WEB_ADMIN_VALUES=` |
| `PINVI_WEB_AUTH_VOLUME` | 줄이 없음 | `kor-travel-pinvi-web-empty` |
| `PINVI_ADMIN_UI_PASSWORD_DB` | 저장소 경로 | 줄을 지운다. 관리 웹의 경로는 compose에 있다 |
| `PINVI_ADMIN_WEB_ORIGIN` | 빈 값 | 관리 화면의 새 주소 하나. 끝에 `/`를 붙이지 않는다 |
| `PINVI_ADMIN_UI_PUBLIC_ORIGINS` | 지금 주소 | 관리 화면의 새 주소 |

나머지 관리 값(아이디, 해시, 두 비밀, 단 수)은 그대로 둔다. 관리 웹과 API가 같은 이름으로 받는다. 운영 콘솔의 실시간 연결이 받는 주소도
`PINVI_ADMIN_WEB_ORIGIN`을 따른다.

1. 지금 PinVi 이미지가 `PINVI_WEB_SURFACE`를 읽는지 확인하고 `k ui-password backup --keep 7`을 한다.
2. 새 주소와 앞단 프록시가 `12806`을 가리키게 한다.
3. 위 표대로 root `.env`를 바꾼다. 하나라도 빠지면 Manager가 PinVi 컨테이너를 만들기 전에 멈추고 빠진 이름을 알린다.
4. **같은 PinVi 버전을 `pinvi-pair rebuild-pinned`로 다시 재구축한다.** API, 공개 웹, 관리 웹이 함께 바뀐다. 관리 웹만 따로 띄우는 명령은 없다.
   옛 공개 웹을 멈춘 뒤에 관리 웹을 띄우므로 두 웹이 저장소를 함께 열지 않는다. 도중에 실패하면 옛 상태로 자동으로 돌아가지 않는다.
5. 새 주소에서 로그인하고, 공개 주소의 `/admin/login`이 관리 화면을 열지 않는지 본다. `k ui-password status`가 "켜짐"이다.
6. 관리 포트의 접속 제한과 단 수는 그다음에 따로 한다([admin-access.md](admin-access.md)).

`.env`만 바꾸고 다른 명령(`ensure` 등)으로 공개 웹을 만들면 Manager가 멈춘다. 관리 웹 없이 공개 웹만 바뀌면 관리 화면이 어디에도 열리지 않기 때문이다.

나눈 뒤에는 `apply-component-ui pinvi`가 거절된다. 두 웹의 이미지가 갈리지 않게 재구축만 쓴다. 재구축과 `rollback-pinvi`는 두 웹을 함께 바꾼다.
비밀번호를 복원하거나 새로 정할 때 멈추는 것은 `pinvi-admin-web-latest`뿐이고, 끝나면 `docker start pinvi-admin-web-latest`로 다시 띄운다.
Manager의 컨테이너 목록에는 관리 웹이 나오지 않는다. 나눈 것을 확인하면 다음 Manager PR에서 `pinvi` target에 등록한다.

**되돌리기.** 관리 화면이 두 곳에 열리지 않게 관리 웹을 먼저 지운다. 관리 웹이 돌고 있으면 재구축, `rollback-pinvi`, 공개 웹을 만드는 다른 명령이 모두 멈춘다. 저장소 볼륨은 지우지 않는다.

```bash
sudo docker rm -f pinvi-admin-web-latest
# root .env를 표의 "나누기 전"으로 되돌리고 같은 버전을 재구축한다
```

## 4. 되돌리기

| 상황 | 버전 0(바꾼 적 없음) | 버전 1 이상 |
|---|---|---|
| 기능 끄기 | `disable <앱>` 뒤 재생성(3절의 명령). 저장소와 볼륨은 남는다. 해시는 그대로 두어도 같은 비밀번호다 | 끄지 않는다. 명령이 거부한다 |
| 앱을 이전 이미지로 | 관문이 통과시키면 그대로 한다 | 같다. 기능이 없는 이미지는 거부된다 |
| 저장소가 사라지거나 손상 | 5절의 복원. 켠 기록이 있으면 `prepare`로 다시 만들지 않는다 | 복원 뒤 그때의 비밀번호로 들어가 바로 바꾼다 |
| Transport를 #462보다 이전 버전으로 | `disable transport`하고 재생성한 **뒤에만** 한다 | **하지 않는다.** 이전 compose에는 볼륨과 경로가 없어 처음 비밀번호가 다시 통한다 |
| Manager를 이 기능이 없는 릴리스로 | 아래 순서 | **하지 않는다.** 옛 구성에는 볼륨과 경로가 없고 관문도 없다. `retire-initial`을 했다면 옛 비밀번호 대신 아무도 로그인하지 못한다 |
| odroid `compose.yml`을 옛 사본으로 | Weather·Geo를 먼저 `disable` | 하지 않는다. 고칠 것만 고친다 |

**Manager를 내리는 순서.** 새 구성으로 만든 관리 화면 컨테이너에는 기능이 꺼져 있어도 경로 변수의 이름이 남는다. 옛 Manager는 그것을 읽지 못해 다음 배포
후보를 거부한다. 그래서 컨테이너를 옛 구성으로 다시 만들어야 한다. 두 호스트 모두 켠 앱을 먼저 `disable`한다(PinVi는 아래).

- **n150**: ① PinVi는 `disable`할 수 없다. 저장소를 쓰는 이미지로 돌고 있으면 먼저 `rollback-pinvi`로 되돌린다(3.7). `forget-previous`를 했거나 되돌릴
  수 없으면 PinVi를 아는 릴리스까지만 내린다. ② 옛 Manager를 설치한다. ③ 그 릴리스의 compose로 Map UI(`service-release recreate map --group ui`),
  PinVi 웹(`service-release recreate pinvi --group ui`), Concierge(`compose-boundary activate-concierge`)를 다시 만든다.
- **odroid**: ① Transport를 #462 이전 커밋으로 배포하고, `compose.yml`에서 Weather와 Geo patch를 되돌린다(`patch -R`). ② 관리 화면 셋을 다시 만든다.
  ③ 그 다음 Manager를 내린다. 순서가 바뀌면 옛 Manager로는 셋을 다시 만들 수 없다.

버전은 로그인한 뒤 앱의 비밀번호 화면이나 `backup` 출력에서 본다. 프로젝트 이름을 바꾸거나 `docker compose down -v`로 볼륨을 지우지 않는다.

`disable`은 Weather의 해시와 빈 `WEATHER_WEB_UI_PASSWORD`를 남긴다. 같은 비밀번호의 해시이므로 로그인은 그대로다. 평문 방식으로 완전히 돌리려면
env 파일에서 `WEATHER_UI_PASSWORD_HASH`와 `WEATHER_WEB_UI_PASSWORD` 줄을 지우고 재생성한다. 평문과 해시의 키가 같은 앱은 `prepare`가
평문을 해시로 **바꿔 쓰므로** 평문이 남지 않는다. 비밀번호를 따로 알고 있는지 `prepare` 전에 확인한다.

## 5. 백업과 복원

켠 앱이 하나라도 있는 호스트마다 `digitie` crontab에 한 줄을 더한다. 시각은 UTC(서버 시간대)이고 n150의 기존 백업(03:30, 03:55, 16:32)과 겹치지
않는다.

**넣기 전에 두 가지를 확인한다.** 폴더에 쓸 수 없으면 로그 파일도 열리지 않아 cron이 아무 흔적 없이 실패한다.

1. `digitie`가 백업 폴더에 쓸 수 있는지 본다.

   ```bash
   B=/home/digitie/backups
   stat -c '%U:%G %a %n' "$B" "$B/ui_password" "$B/ui_password.log" 2>/dev/null
   test -w "$B" && test -x "$B" && echo ok
   ```

   폴더가 없으면 `sudo install -d -o digitie -g digitie -m 0750 "$B"`로 만든다. 있는데 `ok`가 나오지 않으면 `sudo chown digitie: "$B"`와
   `sudo chmod u+rwx "$B"`로 **그 폴더만** 고친다. 안에는 다른 백업이 있으므로 `-R`을 쓰지 않는다. `ui_password`와 `ui_password.log`가 이미 있는데
   소유자가 다르면 그 둘도 `digitie`로 바꾼다. 이 폴더에 쓰던 다른 백업이 있으면 다음 번에 그대로 되는지 본다.
2. crontab에 넣을 줄에서 시각만 뺀 명령을 `digitie`로 한 번 돌리고, 파일이 생겼는지 본다. 파일이 보이면 crontab에 넣고, 다음 날 새 파일이 생겼는지 한 번 더 본다.

   ```bash
   KTDM_BACKUP_ROOT=/home/digitie/backups KTDM_HOST=<호스트> /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh ui_password 14 >>/home/digitie/backups/ui_password.log 2>&1; echo $?
   tail -n 5 /home/digitie/backups/ui_password.log
   ls -l /home/digitie/backups/ui_password    # 켠 앱마다 .sqlite와 .json
   ```

```cron
20 3 * * * KTDM_BACKUP_ROOT=/home/digitie/backups KTDM_HOST=n150 /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh ui_password 14 >>/home/digitie/backups/ui_password.log 2>&1
```

odroid는 `KTDM_HOST=odroid`로 쓴다. 사본은 앱마다 `<앱>-<시각>.sqlite`와 `.json`(버전, sha256)이고 0600이다. 원격 보관을 쓰면 `offbox-sync`가
이 폴더도 옮긴다. 앱을 멈추지 않고 뜬다.

**옛 백업을 복원하면 그때의 비밀번호가 다시 통한다.** 복원한 뒤 화면에서 바로 바꾼다.

**복원하거나 새로 정한 뒤에는 `docker start`가 아니라 재생성한다.** 멈춘 컨테이너는 만들 때의 환경을 그대로 갖고 있다. 그대로 띄우면 env 파일에서 바꾼
값이 들어가지 않아 옛 처음 비밀번호가 다시 통할 수 있다. 3절의 `recreate … --only`는 고른 서비스가 멈춰 있어도 되고, Concierge의
`activate-concierge`도 그렇다.

```bash
docker stop <관리 화면 컨테이너>
k ui-password restore <앱> --from /home/digitie/backups/ui_password/<앱>-<시각>.sqlite --confirm
# 3절의 재생성 명령
```

**PinVi는 `restore`와 `reset`을 하는 동안 사용자 화면도 열리지 않는다.** 같은 컨테이너다. 끝나면 바로 다시 만든다.

컨테이너가 이미 지워졌으면 `--image <배포할 이미지 ID>`를 더한다. 볼륨이 없으면 만들고, 있으면 저장소 파일만 바꾼다. 백업은 넣기 전에 앱과 같은 방법으로
검사한다. 손상됐거나 계정이 다르면 거부하고 지금 저장소를 그대로 둔다. `retire-initial` 뒤에는 버전 0 백업도 거부한다. 그 백업으로는 아무도 로그인할 수 없다.

복원하면 열려 있던 로그인이 모두 끝난다. 계정 표가 없는 버전 0 백업만 끝내지 못하며, 그때는 명령이 알린다. 계정이 여럿이면 껐던 계정과 옛
비밀번호도 백업한 때로 돌아간다. **로그인한 뒤 계정 목록을 보고, 껐던 계정이 켜졌으면 다시 끈다.**

**비밀번호를 잊었거나 첫 계정으로 들어갈 수 없을 때**는 새로 정한다. 다른 관리자가 있으면 이 명령 대신 앱의 계정 화면에서 초기화한다.

```bash
docker stop <관리 화면 컨테이너>
k ui-password reset <앱> --confirm      # 새 비밀번호를 두 번 묻는다. 화면에 보이지 않는다
# 3절의 재생성 명령
```

새 비밀번호는 화면과 같은 기준이다(12자 이상, 1024바이트 이하, 제어 문자 없음). 새 비밀번호로 로그인되는지 확인한다. Map은 3.3처럼 `--module-image`를 더한다. 백업을 새로 뜨고 3.8의 6~8을 한다.

`reset`은 저장소를 남기고 첫 계정만 고친다. 꺼진 계정은 켜고, 만료된 임시 비밀번호 상태를 풀고, `admin` 권한을 주고, 그 계정의 로그인을 끝낸다. 버전은 1
올라간다. 더한 계정, 계정 ID, 기록은 그대로다. 앱이 비정상 종료해 저널이 남은 저장소도 되살려 고친다.

읽지 못한 저장소를 덮기 전에는 `reset`과 `restore` 모두 같은 볼륨에 `password.sqlite.broken-<시각>` 사본을 남긴다. 옛 해시가 들어 있으므로 원인을 찾은 뒤
지운다. 사본을 남기지 못하면 아무것도 바꾸지 않는다.

저장소가 없거나 깨졌을 때만 새로 만든다(버전 0). **그때는 더한 계정이 모두 사라진다.** 쓸 수 있는 백업이 있으면 `restore`를 먼저 한다. 사라진 아이디를
다른 사람에게 주지 않는다. 저장소의 계정 이름이 설정과 다르거나 표의 모양을 모르면 아무것도 바꾸지 않고 멈춘다.

### 5.1 재생성이 막힐 때

켜거나 복원하는 도중에 끊기면 컨테이너가 멈췄거나 없을 수 있다. 먼저 몇 개인지 본다. 프로젝트는 1절 표의 볼륨 이름에서 `_` 앞부분이다.

```bash
docker ps -a --filter label=com.docker.compose.project=<프로젝트> --filter label=com.docker.compose.service=<서비스> \
  --format '{{.Names}}  {{.Status}}'
```

| 상태 | 할 일 |
|---|---|
| 하나가 멈춰 있음(`Exited`, `Created`) | `enable`이 끝나지 않았으면 다시 한다. 그 다음 3절의 재생성 명령 |
| 하나가 떠 있지만 unhealthy | `docker stop` 뒤 3절의 재생성 명령 |
| 둘이 있음 | compose가 바꾸다 끊긴 것이다. 이름 앞에 영문과 숫자 12자리가 붙은 쪽이 떠 있지 않은 것을 확인하고 `docker rm`으로 지운다. 남은 것에 맞는 줄을 따른다 |
| 하나가 있지만 이미지가 표식과 다름(새 이미지 배포가 실패함) | `docker stop` 뒤 아래 명령 |
| 없음 | 아래 명령. Concierge는 `activate-concierge`가 새로 만든다 |

컨테이너가 없거나 이미지가 표식과 다르면 `recreate`는 거부한다. 표식의 이미지로 고정된 compose 인자를 받아 관문을 통과한 뒤 그 서비스만 만든다. 저장소도
복원해야 하면 `restore`나 `reset`을 `--image <표식의 이미지 ID>`로 먼저 한다.

```bash
A=<앱> G=<묶음> S=<서비스>          # 3절 재생성 명령의 값
mapfile -t C < <(k service-release compose-args "$A" --group "$G" | python3 -c 'import json,sys; print("\n".join(json.load(sys.stdin)["argv"]))')
sudo "${C[@]}" config --format json | k ui-password gate "$A" \
  && sudo "${C[@]}" up -d --no-deps --no-build --pull never "$S"
k service-release verify "$A" --ui-password-gated --json
```

관문이 거부하면 만들지 않는다. 표시된 이유부터 고친다. 다른 배포가 도는 동안에는 하지 않는다. 이 명령은 Manager 배포 잠금을 잡지 않는다.

## 6. 확인한 것(2026-12-22)

격리 리허설을 여섯 앱 모두에서 했다. Map·Concierge·Weather·Transport·Geo는 운영에 있는 것과 같은 이미지로, Forest는 저장소 소스로 만든 이미지로, 시험
비밀번호만 써서 정식 compose의 서비스 정의를 그대로 띄웠다. 앱 뒤의 API는 대역 서버다. arm64 이미지는 에뮬레이션으로 돌렸다.

| 단계 | 결과 |
|---|---|
| 켜기 전, 해시 전환 뒤, 켠 뒤 | 같은 비밀번호로 로그인된다. 켜면 버전 0이다(Forest는 첫 배포부터 켬) |
| `prepare`를 두 번 | 두 번째는 아무것도 바꾸지 않는다 |
| 비밀번호 변경(버전 1) | 새 비밀번호 200, 옛 비밀번호 401 |
| 컨테이너 재생성, 이전 이미지로 되돌리기(Concierge·Weather·Transport·Geo) | 새 비밀번호만 통한다 |
| 기능이 없는 이미지로 되돌리기, 버전 1에서 끄기 | 거부 |
| `retire-initial` 뒤 재생성 | 새 비밀번호만 통한다 |
| 경로가 빠진 배포 | 관문이 거부. 관문 없이 억지로 띄워도 `retire-initial` 덕에 옛 비밀번호가 401이다 |
| 볼륨이 사라진 배포와 `prepare` | 거부. 새 볼륨이나 저장소를 만들지 않는다 |
| 백업 뒤 다시 변경(버전 2), 버전 1 백업 복원 | 버전 1 때의 비밀번호만 통한다 |
| 켜는 중에 끊긴 뒤 다시 켜기, 손상된 백업과 폐기 뒤 버전 0 백업의 복원 거부, `reset`(Concierge 이미지) | 저장소를 잃지 않고 이어진다. 거부하면 저장소가 그대로다 |

관리 화면이 멈추는 시간은 amd64에서 컨테이너를 만든 뒤 1~2초였다. arm64 실기의 시간은 재지 못했다.

#752의 인수 조건:

| 조건 | 충족한 방법 |
|---|---|
| 미지원, 의도한 비활성, 저장소 미구성을 구분 | `status`와 화면이 미지원 / 꺼짐(기본값) / 꺼짐(해시 전환 필요) / 저장소 미구성 / 켜짐 / 확인 불가를 나눈다. 로그인 가능 여부는 따로 적는다 |
| 배포 전 점검과 운영 화면에 가용 여부와 조치 표시, 비밀은 남기지 않음 | "사전 점검"의 앱별 행과 `status`. 배포 전 관문. 값이 출력과 예외에 나오지 않는 것을 시험이 본다 |
| 미설정, 읽기 전용, 정상 쓰기, 컨테이너 교체 후 유지 | 격리 컨테이너에서 확인: 미설정 503과 기존 로그인 정상 / 읽기 전용은 조회 200, 변경 503 / 쓰기 가능하면 변경 200, 버전 1 / 재생성 뒤 유지 |

읽기 전용일 때 조회가 200이므로 **조회 응답만으로 켜졌다고 판단하지 않는다.** 앱의 응답은 저장소 미설정과 저장소 고장을 같은 503으로 준다. 코드를
나누는 일은 common 작업에 전달했다.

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

경로 값은 `/var/lib/kor-travel/<앱>-ui/auth/password.sqlite`이고 Geo만 `/var/lib/ktg-ui-auth/private/password.sqlite`다. 앱의 정본 표는
`services/ui_password_rotation.py`의 `APPS`다.

**관문.** 켠 앱은 이 호스트의 `/var/lib/kor-travel-docker-manager-public/ui-password/<앱>.json`에 적힌다(비밀 없음). Manager가 compose로
컨테이너를 만드는 모든 경로(`service-release`, `activate-concierge`, `rebuild-pinned`, 후보 배포, 되돌리기)는 컨테이너를 멈추기 전에 다음을 본다.
Transport와 Forest의 배포 스크립트, 손으로 돌리는 compose는 `ui-password gate`로 같은 것을 본다. 하나라도 어긋나면 배포를 시작하지 않는다.

- 켠 앱인데 경로 변수가 없음, 경로가 다름, 볼륨이 없음, 읽기 전용, 켤 때와 다른 볼륨
- 저장소 파일이 없음, 손상됨, 권한이나 소유자가 다름, 계정이 다름
- 새로 띄울 이미지에 비밀번호 변경 기능이 없음(옛 이미지로 되돌리기)
- 아직 바꾸지 않았는데(버전 0) 해시가 없어 아무도 로그인할 수 없음

사라진 저장소를 자동으로 만들지 않는다. `prepare`도 켠 기록이 있으면 멈춘다. 백업에서 복원한다(5절).

## 2. 명령

`--confirm`이 필요한 명령은 Manager 배포 잠금 안에서 돈다. 실행 중인 컨테이너를 바꾸는 명령은 없다.

| 명령 | 하는 일 |
|---|---|
| `k ui-password status` | 앱마다 가용 여부, 로그인 방식, 할 일. 0 정상·꺼짐, 1 설정 확인 필요, 2 확인 불가. 운영 화면 "사전 점검"과 같은 내용 |
| `k ui-password prepare <앱> --confirm` | 평문이면 같은 비밀번호의 PBKDF2 해시를 만들어 env 파일에 넣고, 볼륨과 저장소를 만들고 확인한다. 다시 돌려도 있는 해시와 저장소는 그대로다 |
| `k ui-password enable <앱> --confirm` | 저장소를 확인하고 env 파일에 경로를 넣고 기록한다. 다음 재생성부터 켜진다 |
| `k ui-password disable <앱> --confirm` | 버전 0일 때만 끈다 |
| `k ui-password retire-initial <앱> --confirm` | 버전 1 이상일 때 env의 처음 해시를 아무도 모르는 값의 해시로 바꾼다 |
| `k ui-password backup --keep N` | 켠 앱의 저장소를 `$KTDM_BACKUP_ROOT/ui_password`에 뜬다 |
| `k ui-password restore <앱> --from <파일> --confirm` | 멈춘 앱의 저장소를 백업으로 되돌린다 |
| `… config --format json \| k ui-password gate <앱>` | Manager 밖의 compose 배포가 부르는 관문. 0 통과, 1 거부, 2 확인 불가 |

Weather의 `WEATHER_UI_PASSWORD`는 Dagster도 쓰므로 지우지 않는다. `prepare`는 `WEATHER_WEB_UI_PASSWORD=`(빈 값)를 더해 웹 컨테이너에서만 평문을 비운다.

## 3. 켜는 순서

2026-12-22 읽기 전용 확인: 다섯 앱 모두 꺼짐이다. **지금 배포된 이미지에 모두 기능이 있어 앱을 새로 빌드하지 않아도 된다.** Map·Concierge·Geo는
해시로, Weather·Transport는 평문으로 로그인한다. env 파일의 값은 다섯 앱 모두 실행 중인 컨테이너와 같다.

한 앱씩 한다. 멈추는 것은 관리 화면 컨테이너 하나이고 재생성 동안만이다(6절에 측정값). Concierge만 API·MCP·Dagster code-server도 함께
다시 만들어지므로 실행 중인 작업이 없을 때 한다. 수집, 공개 API, 다른 앱은 멈추지 않는다.

**0. 새 Manager를 두 호스트에 먼저 설치한다**([prod-deployment.md](prod-deployment.md) §2). Transport compose를 먼저 배포하면 지금의 Manager가 값 없는
선언을 읽지 못해 release 검증이 실패한다. 이때 앱은 그대로 돌지만 배포 확인이 끝나지 않는다. 설치 뒤 `k ui-password status`가 다섯 앱을 꺼짐으로 보이는지 본다.

### 3.1 Weather (odroid)

```bash
cd /opt/kor-travel-odroid
sudo cp -p compose.yml "compose.yml.before-ui-password"
sudo patch --dry-run -p1 < /opt/kor-travel-docker-manager/deploy/ui-password/odroid-host-compose.weather.patch
sudo patch -p1 < /opt/kor-travel-docker-manager/deploy/ui-password/odroid-host-compose.weather.patch
k ui-password prepare weather --confirm
k ui-password enable weather --confirm
k service-release resolve weather --group main --only kor-travel-weather-web --json
k service-release recreate weather --group main --only kor-travel-weather-web --confirm --wait-timeout 180 --json
```

patch와 재생성 사이에 다른 Weather 배포를 끼우지 않는다. `--dry-run`이 어긋나면 `compose.yml`이 바뀐 것이다. 멈추고 patch를 다시 만든다.

### 3.2 Transport (odroid)

먼저 kor-travel-transport PR #462를 병합하고 관리 웹을 한 번 배포한다. 이때는 꺼진 상태 그대로다. 그 다음:

```bash
k ui-password prepare transport --confirm
k ui-password enable transport --confirm
k service-release recreate transport --group admin --only transport-admin-web --confirm --wait-timeout 180 --json
```

### 3.3 Map (n150)

Map 이미지에는 저장소를 만드는 공용 모듈이 없다. 같은 호스트의 Concierge 이미지를 준비에만 빌려 쓴다.

```bash
k ui-password prepare map --module-image "$(docker inspect -f '{{.Image}}' kor-travel-concierge-ui-latest)" --confirm
k ui-password enable map --confirm
k service-release recreate map --group ui --confirm --wait-timeout 180 --json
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
k ui-password prepare geo --confirm
k ui-password enable geo --confirm
k service-release recreate geo --group main --only kor-travel-geo-ui --confirm --wait-timeout 180 --json
```

### 3.6 Forest (n150, 첫 배포)

평문으로 띄우는 단계를 두지 않는다. 순서는 [forest-onboarding.md](forest-onboarding.md) §4에 있다. 첫 비밀번호는 Transport 관리 화면과 같은
값이며, 소유자가 `scripts/copy-transport-password-to-forest.py`를 먼저 실행해 해시를 넣는다. 컨테이너가 아직 없으므로 이미지를 지정한다.
`FOREST_UI_PASSWORD`가 비어 있을 때만 터미널에서 비밀번호를 묻는다.

```bash
k ui-password prepare forest --image <배포할 관리 웹 이미지 ID> --confirm
k ui-password enable forest --image <같은 이미지 ID> --confirm
```

### 3.7 앱마다 확인

1. `k ui-password status`가 "켜짐"이다.
2. **지금 쓰는 비밀번호**로 로그인된다. 설정의 비밀번호 화면이 열리고 버전이 0이다.
3. 5절의 cron 명령을 `digitie`로 한 번 손으로 돌려 백업을 뜬다. 로그의 버전이 0이다.

여기까지가 켜기다. 비밀번호를 바꾸는 것은 소유자가 정한 때에 화면에서 한다. 바꾼 뒤에는 이어서:

4. 새 비밀번호로 로그인되고 옛 비밀번호가 401인지 본다.
5. `k ui-password retire-initial <앱> --confirm`, 3절의 재생성 명령을 한 번 더, 4를 다시 확인한다.
6. 백업을 새로 뜬다. 변경 전 백업은 옛 비밀번호를 되살리므로 필요 없으면 지운다(원격 보관본 포함).

## 4. 되돌리기

| 상황 | 버전 0(바꾼 적 없음) | 버전 1 이상 |
|---|---|---|
| 기능 끄기 | `disable <앱>` 뒤 재생성. 저장소와 볼륨은 남는다. 해시는 그대로 두어도 같은 비밀번호다 | 끄지 않는다. 명령이 거부한다 |
| 앱을 이전 이미지로 | 관문이 통과시키면 그대로 한다 | 같다. 기능이 없는 이미지는 거부된다 |
| 저장소가 사라지거나 손상 | 5절의 복원. 켠 기록이 있으면 `prepare`로 다시 만들지 않는다 | 복원 뒤 그때의 비밀번호로 들어가 바로 바꾼다 |
| Manager를 이 기능이 없는 릴리스로 | Map·Concierge를 먼저 `disable`하고 재생성한 뒤 내린다 | **하지 않는다.** 옛 `docker-compose.yml`에는 볼륨과 경로가 없고 관문도 없다. 꼭 필요하면 Map·Concierge UI를 다시 만들지 않는다. `retire-initial`을 했다면 다시 만들어도 옛 비밀번호는 통하지 않고 로그인이 막힌다 |
| odroid `compose.yml`을 옛 사본으로 | Weather·Geo를 먼저 `disable` | 하지 않는다. 고칠 것만 고친다 |

버전은 로그인한 뒤 앱의 비밀번호 화면이나 `backup` 출력에서 본다. 프로젝트 이름을 바꾸거나 `docker compose down -v`로 볼륨을 지우지 않는다.

`disable`은 Weather의 해시와 빈 `WEATHER_WEB_UI_PASSWORD`를 남긴다. 같은 비밀번호의 해시이므로 로그인은 그대로다. 평문 방식으로 완전히 돌리려면
env 파일에서 `WEATHER_UI_PASSWORD_HASH`와 `WEATHER_WEB_UI_PASSWORD` 줄을 지우고 재생성한다. Transport는 평문을 해시로 **바꿔 쓴** 것이라 env에
평문이 남지 않는다. 비밀번호를 따로 알고 있는지 `prepare` 전에 확인한다.

## 5. 백업과 복원

켠 앱이 하나라도 있는 호스트마다 `digitie` crontab에 한 줄을 더한다. n150은 `CRON_TZ=UTC`이며 기존 백업(03:30, 03:55, 16:32)과 겹치지 않는
시각이다. odroid에는 `digitie` crontab이 없으므로 `CRON_TZ=UTC` 줄도 함께 넣는다. 백업 폴더는 두 호스트에 있다.

```cron
20 3 * * * KTDM_BACKUP_ROOT=/home/digitie/backups KTDM_HOST=n150 /opt/kor-travel-docker-manager/scripts/run-standalone-backup.sh ui_password 14 >>/home/digitie/backups/ui_password.log 2>&1
```

odroid는 `KTDM_HOST=odroid`로 쓴다. 사본은 앱마다 `<앱>-<시각>.sqlite`와 `.json`(버전, sha256)이고 0600이다. 원격 보관을 쓰면 `offbox-sync`가
이 폴더도 옮긴다. 앱을 멈추지 않고 뜬다.

**옛 백업을 복원하면 그때의 비밀번호가 다시 통한다.** 복원한 뒤 화면에서 바로 바꾼다.

```bash
docker stop <관리 화면 컨테이너>
k ui-password restore <앱> --from /home/digitie/backups/ui_password/<앱>-<시각>.sqlite --confirm
# 3절의 재생성 명령
```

컨테이너가 이미 지워졌으면 `--image <배포할 이미지 ID>`를 더한다. 볼륨이 없으면 만들고, 있으면 저장소 파일만 바꾼다.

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

관리 화면이 멈추는 시간은 amd64에서 컨테이너를 만든 뒤 1~2초였다. arm64 실기의 시간은 재지 못했다.

#752의 인수 조건:

| 조건 | 충족한 방법 |
|---|---|
| 미지원, 의도한 비활성, 저장소 미구성을 구분 | `status`와 화면이 미지원 / 꺼짐(기본값) / 꺼짐(해시 전환 필요) / 저장소 미구성 / 켜짐 / 확인 불가를 나눈다. 로그인 가능 여부는 따로 적는다 |
| 배포 전 점검과 운영 화면에 가용 여부와 조치 표시, 비밀은 남기지 않음 | "사전 점검"의 앱별 행과 `status`. 배포 전 관문. 값이 출력과 예외에 나오지 않는 것을 시험이 본다 |
| 미설정, 읽기 전용, 정상 쓰기, 컨테이너 교체 후 유지 | 격리 컨테이너에서 확인: 미설정 503과 기존 로그인 정상 / 읽기 전용은 조회 200, 변경 503 / 쓰기 가능하면 변경 200, 버전 1 / 재생성 뒤 유지 |

읽기 전용일 때 조회가 200이므로 **조회 응답만으로 켜졌다고 판단하지 않는다.** 앱의 응답은 저장소 미설정과 저장소 고장을 같은 503으로 준다. 코드를
나누는 일은 common 작업에 전달했다.

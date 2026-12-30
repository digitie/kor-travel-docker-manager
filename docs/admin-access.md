# 관리 화면 접속 제한

앱과 관리 도구의 화면 포트에 정해진 곳에서만 접속하게 한다. 사람은 도메인으로 들어온다. 규칙은 서버의 nftables에 넣고
`ktdctl admin-access`로만 바꾼다. 코드는 `services/admin_access.py`다.

## 1. 무엇을 막는가

대상은 `config/docker-targets.yml`에서 `admin_access`가 있는 화면 포트와 Manager 자신의 두 포트(`manager-ui`, `manager-api`), 별도로 선택한 PinVi 전용 관리 웹이다. 그 포트에 접속할 수 있는 곳은 셋이다.

| 접속하는 곳 | 어디서 정하는가 |
|---|---|
| 서버 자신 | 항상 허용. host 네트워크로 도는 컨테이너도 여기에 든다. bridge 네트워크의 컨테이너가 서버 주소로 부르는 것은 아니다 |
| 도메인 접속을 넘겨 주는 앞단 프록시 | root `.env`의 `KTDM_ADMIN_ACCESS_PROXY_ADDRS` |
| 다른 Manager 서버 | `admin_access.container`만 지정한 앱과 `manager-api`만. 그 서버의 Manager가 상태를 보고 Prometheus가 수집한다. 주소는 `hosts` |

- 나머지는 IPv4와 IPv6 모두 바로 끊는다. 이미 맺은 접속도 끊는다.
- SSH, 공개 웹, 앱 API, 모니터링 포트는 검사하지 않는다. 등록된 다른 포트를 관리 화면으로 적으면 설정 검증이 거부한다.
- 전용 표 `inet ktdm_admin_access` 하나만 쓴다. Docker와 다른 방화벽의 표는 읽지도 바꾸지도 않는다.
- 앱이 host 네트워크일 때만 맞다. bridge 네트워크로 포트를 publish하는 앱은 이 규칙을 지나지 않는다.
- 관리 화면을 서버 주소로 부르는 컨테이너는 host 네트워크여야 한다. bridge 컨테이너는 자기 주소로 들어와 막힌다.
- PC에서 직접 봐야 하면 `ssh -L <PC 포트>:127.0.0.1:<화면 포트> <서버>`를 쓴다.

관리 도구는 다음 이름으로 쓴다.

| 이름 | 화면 | 메모 |
|---|---|---|
| `gra` | Grafana | |
| `storage` | RustFS 콘솔 | S3 API는 제한하지 않는다 |
| `dagster` | 공용 Dagster | 앱의 링크도 도메인으로 연다 |
| `manager-ui` | Manager 화면 | |
| `manager-api` | Manager API와 WebSocket | 다른 서버의 Prometheus가 지표를 받는다 |

등록만 해서는 아무것도 막히지 않는다. 아래 `apply`와 `confirm`을 해야 걸린다.

## 2. 명령

모두 root로 실행한다.

| 명령 | 하는 일 |
|---|---|
| `ktdctl admin-access plan <앱>` | 넣을 규칙을 출력만 한다. 서버 주소가 나오므로 공개된 곳에 옮기지 않는다 |
| `ktdctl admin-access apply <앱>` | 확정된 앱에 이 앱을 더해 넣는다. 3분 안에 `confirm`하지 않으면 확정된 규칙으로 돌아간다 |
| `ktdctl admin-access confirm` | 넣은 규칙을 확정한다. 재부팅 뒤에도 유지된다 |
| `ktdctl admin-access off [<앱>]` | 그 앱(이름이 없거나 `all`이면 전부)의 제한을 바로 풀고 푼 채로 둔다. 확인을 기다리던 규칙도 함께 푼다. 등록 파일이 없거나 깨져도 된다 |
| `ktdctl admin-access status [--json]` | 걸린 규칙이 확정본과 같은지 본다. 종료 코드 0 정상, 1 확인 필요, 2 확인 불가. 같은 판정을 수집 경보 `admin_access`가 계속 한다([plane-watchdog.md](plane-watchdog.md) §3.5) |

### PinVi 관리 웹을 분리할 때

`pinvi-admin-web`은 배포 대상에 추가하지 않고 이 명령에서만 명시적으로 선택한다. 처음에는 상태 목록에 없고 제한을 걸면 나타난다.
공개 웹과 관리 화면을 함께 여는 `pinvi`에는 걸 수 없다. 이 규칙은 전용 포트만 제한하며 공개 웹과 API를 보호하지 않는다.

1. [관리 화면 분리 절차](ui-password.md) §3.9의 승인과 준비를 먼저 확인한다. 신뢰 단 수는 비운다.
   실제 Compose와 수신 프로세스가 등록과 일치하는지 확인한다. 분리 전이면 전용 포트가 비어 있고 예약됐는지 확인한다.
   host 네트워크와 기본 전용 포트만 지원한다. 다른 override와 실제 포트 점유는 이 명령이 검사하지 못한다.
2. 아래 절차에서 앱 이름으로 `pinvi-admin-web`을 쓴다. 분리 전에는 포트를 먼저 제한할 수 있다.
   이때 규칙 확인과 웹 경로 검증은 별개다. 확인 대기 만료나 재부팅 뒤에는 확정 상태를 다시 확인한다.
3. 분리 후 공개 웹의 관리 경로가 닫혔는지 확인한다. 전용 웹은 다른 Manager에 예외를 주지 않지만 로컬 접속과 등록한 프록시는 허용한다.
   같은 호스트의 프로세스와 host 네트워크 컨테이너, 터널, 다른 프록시의 우회 가능성도 확인한다.
   프록시 주소 수로 단 수를 정하지 않는다. 모든 진입 경로의 전달 헤더 처리와 고정된 신뢰 구간을 입증하기 전에는
   `PINVI_ADMIN_UI_TRUSTED_PROXY_HOPS`를 비워 둔다. 규칙을 풀기 전에도 신뢰를 먼저 끄고 웹을 다시 만들어 적용을 확인한다.

## 3. 앱 하나 켜기

앱은 하나씩 한다. 시작하기 전에 그 서버에 SSH를 하나 더 열어 둔다.

1. root `.env`에 `KTDM_ADMIN_ACCESS_PROXY_ADDRS`를 넣는다. `plan <앱>`으로 규칙을 읽어 본다.
2. `apply <앱>`을 한다. 3분을 센다.
3. 3분 안에 셋을 본다.
   - 도메인의 로그인 화면이 열린다.
   - 두 서버의 Manager가 보는 그 앱의 상태(`GET /api/v1/containers`의 `status`)가 `apply` 전과 같다. 대시보드 목록은 다른 서버의 앱을 보이지 않는다.
     상대 서버에서 `refused`로 바뀌었으면 막힌 것이다.
   - 그 화면을 Prometheus가 수집하면 수집이 정상이다.
4. 셋 다 맞고, 허용하지 않은 PC에서 `서버주소:포트`가 끊기면 `confirm`한다. **하나라도 틀리면 아무것도 하지 않고 풀리게 둔다.**
5. 앱의 프록시 단 수를 켠다([docker-management.md](docker-management.md)의 "관리 화면의 프록시 단 수"). 제한을 확정하기 전에는 켜지 않는다.
6. 도메인으로 가짜 `X-Forwarded-For`를 붙여 요청하고, 앱이 실제 접속 주소를 기록하는지 본다.

되돌릴 때는 5번의 값을 먼저 켜기 전 값으로 하고 `off <앱>`을 한다.

관리 도구는 앱을 모두 켠 뒤 `gra`, `storage`, `dagster`, `manager-ui`, `manager-api` 순서로 한다. 다른 앱에 주는 영향이 작은 것부터다.
3번에서는 앱 대신 다음을 본다.

- `storage`: 콘솔 로그인과 앱의 사진 올리기가 모두 된다.
- `dagster`: 도메인에서 로그인하고 실행 목록이 실시간으로 바뀐다.
- `manager-api`: 도메인의 대시보드가 실시간 동기화 상태이고, 두 서버의 Manager 지표 수집이 정상이다.

`manager-*`를 잘못 걸어도 SSH는 막히지 않는다. `ktdctl admin-access off manager-api`는 API가 아니라 서버에서 바로 실행된다.

## 4. 문제가 생겼을 때

| 증상 | 할 일 |
|---|---|
| 도메인 화면이 열리지 않는다 | `off <앱>`. 앞단이 다른 주소로 접속하는지 본다 |
| 수집 경보 "관리 화면 접속 제한" | `status`를 보고 아래를 따른다. 바로 고치지 못하면 제한을 켜면서 올린 프록시 단 수를 그 전 값으로 되돌린다. Weather는 `0`이면 로그인할 수 없으므로 `0`으로 낮추지 않는다 |
| `status`가 `drift` | 다른 도구가 규칙을 지웠거나 바꿨다. `apply <앱>`과 `confirm`으로 다시 넣는다. `nftables.service`나 `ufw`를 켰는지 본다 |
| `status`가 `outdated` | 포트, 서버 주소, 프록시 주소가 바뀌었다. 확정된 앱 하나에 `apply`와 `confirm`을 하면 전체가 새 값으로 바뀐다 |
| `apply`가 "켜져 있지 않아" | `systemctl is-enabled ktdm-admin-access.service`. Manager 설치기가 켠다 |
| 확정본이 깨져 `off <앱>`이 실패한다 | `off`로 전부 풀고 남길 앱을 다시 `apply`, `confirm`한다 |
| `ktdctl`이 실행되지 않는다 | `nft delete table inet ktdm_admin_access`로 바로 풀고, `rm /var/lib/kor-travel-docker-manager/admin-access/confirmed.nft`로 재부팅 뒤에도 풀린 채로 둔다 |

이 기능이 없는 Manager로 되돌려도 확정한 규칙은 그대로 남는다. 되돌리기 전에 `off`를 하거나 위의 마지막 줄을 쓴다.

## 5. 어떻게 동작하는가

- `apply`는 규칙을 빈 네트워크 namespace에 먼저 넣어 검사한다. 그다음 되돌리는 타이머(`ktdm-admin-access-rollback.timer`)를 걸고 나서
  규칙을 넣는다. 규칙 파일은 한 transaction이라 일부만 들어가지 않는다. 명령이나 SSH가 중간에 끊겨도 타이머가 되돌린다.
- 확정본은 `/var/lib/kor-travel-docker-manager/admin-access/confirmed.nft` 하나다. 부팅 때 `ktdm-admin-access.service`가 네트워크보다 먼저 넣는다.
  부팅과 자동 해제는 Python을 쓰지 않는다.
- 타이머는 끝날 때 그 확정본을 넣고, 없거나 넣지 못하면 표를 지운다. 막힌 채로 남기지 않는다.
- `confirm`은 확정본을 바꾸는 한 순간에 끝난다. 그 전에 끊기면 타이머가 풀고, 그 뒤에 끊기면 타이머가 같은 규칙을 다시 넣는다.

## 6. 시험

`scripts/admin-access-isolated-e2e`가 개발 PC의 컨테이너에서 진짜 nftables와 systemd로 본다(약 12분). 프록시, 다른 서버, 그 밖의 PC,
IPv6 접속, 자동 해제, 재부팅, 두 번 적용, 중간 실패, `confirm` 도중 중단, `off`를 확인한다. 규칙이나 unit을 바꾸면 다시 돌린다.

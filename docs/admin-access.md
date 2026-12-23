# 관리 화면 접속 제한

앱의 관리 화면 포트에 정해진 곳에서만 접속하게 한다. 사람은 도메인으로 들어온다. 규칙은 서버의 nftables에 넣고
`ktdctl admin-access`로만 바꾼다. 코드는 `services/admin_access.py`다.

## 1. 무엇을 막는가

대상은 `config/docker-targets.yml`에서 `admin_access`가 있는 앱의 관리 화면 포트뿐이다. 그 포트에 접속할 수 있는 곳은 셋이다.

| 접속하는 곳 | 어디서 정하는가 |
|---|---|
| 서버 자신 | 항상 허용 |
| 도메인 접속을 넘겨 주는 앞단 프록시 | root `.env`의 `KTDM_ADMIN_ACCESS_PROXY_ADDRS` |
| 다른 Manager 서버 | 화면이 registry의 컨테이너로 등록된 앱만. 그 서버의 Manager가 상태를 보고 Prometheus가 수집한다. 주소는 `hosts` |

- 나머지는 IPv4와 IPv6 모두 바로 끊는다. 이미 맺은 접속도 끊는다.
- SSH, 공개 웹, API, 모니터링 포트는 검사하지 않는다. 등록된 다른 포트를 관리 화면으로 적으면 설정 검증이 거부한다.
- 전용 표 `inet ktdm_admin_access` 하나만 쓴다. Docker와 다른 방화벽의 표는 읽지도 바꾸지도 않는다.
- 앱이 host 네트워크일 때만 맞다. bridge 네트워크로 포트를 publish하는 앱은 이 규칙을 지나지 않는다.
- PC에서 직접 봐야 하면 `ssh -L <PC 포트>:127.0.0.1:<화면 포트> <서버>`를 쓴다.

등록만 해서는 아무것도 막히지 않는다. 아래 `apply`와 `confirm`을 해야 걸린다.

## 2. 명령

모두 root로 실행한다.

| 명령 | 하는 일 |
|---|---|
| `ktdctl admin-access plan <앱>` | 넣을 규칙을 출력만 한다. 서버 주소가 나오므로 공개된 곳에 옮기지 않는다 |
| `ktdctl admin-access apply <앱>` | 확정된 앱에 이 앱을 더해 넣는다. 3분 안에 `confirm`하지 않으면 확정된 규칙으로 돌아간다 |
| `ktdctl admin-access confirm` | 넣은 규칙을 확정한다. 재부팅 뒤에도 유지된다 |
| `ktdctl admin-access off [<앱>]` | 그 앱(이름이 없으면 전부)의 제한을 바로 풀고 푼 채로 둔다. 확인을 기다리던 규칙도 함께 푼다 |
| `ktdctl admin-access status [--json]` | 걸린 규칙이 확정본과 같은지 본다. 종료 코드 0 정상, 1 확인 필요, 2 확인 불가 |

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

되돌릴 때는 5번의 값을 먼저 원래대로 하고 `off <앱>`을 한다.

## 4. 문제가 생겼을 때

| 증상 | 할 일 |
|---|---|
| 도메인 화면이 열리지 않는다 | `off <앱>`. 앞단이 다른 주소로 접속하는지 본다 |
| `status`가 `drift` | 다른 도구가 규칙을 지웠거나 바꿨다. `apply <앱>`과 `confirm`으로 다시 넣는다. `nftables.service`나 `ufw`를 켰는지 본다 |
| `status`가 `outdated` | 포트, 서버 주소, 프록시 주소가 바뀌었다. 확정된 앱 하나에 `apply`와 `confirm`을 하면 전체가 새 값으로 바뀐다 |
| `apply`가 "켜져 있지 않아" | `systemctl is-enabled ktdm-admin-access.service`. Manager 설치기가 켠다 |
| `ktdctl`이 실행되지 않는다 | `nft delete table inet ktdm_admin_access`로 바로 풀고, `rm /var/lib/kor-travel-docker-manager/admin-access/confirmed.nft`로 재부팅 뒤에도 풀린 채로 둔다 |

이 기능이 없는 Manager로 되돌려도 확정한 규칙은 그대로 남는다. 되돌리기 전에 `off`를 하거나 위의 마지막 줄을 쓴다.

## 5. 어떻게 동작하는가

- `apply`는 규칙을 빈 네트워크 namespace에 먼저 넣어 검사한다. 그다음 되돌리는 타이머(`ktdm-admin-access-rollback.timer`)를 걸고 나서
  규칙을 넣는다. 규칙 파일은 한 transaction이라 일부만 들어가지 않는다. 명령이나 SSH가 중간에 끊겨도 타이머가 되돌린다.
- 확정본은 `/var/lib/kor-travel-docker-manager/admin-access/confirmed.nft` 하나다. 부팅 때 `ktdm-admin-access.service`가 네트워크보다 먼저 넣는다.
  부팅과 자동 해제는 Python을 쓰지 않는다.
- 되돌리는 규칙을 넣지 못하면 표를 지운다. 막힌 채로 남기지 않는다.

## 6. 시험

`scripts/admin-access-isolated-e2e`가 개발 PC의 컨테이너에서 진짜 nftables와 systemd로 본다(약 8분). 프록시, 다른 서버, 그 밖의 PC,
IPv6 접속, 자동 해제, 재부팅, 두 번 적용, 중간 실패, `off`를 확인한다. 규칙이나 unit을 바꾸면 다시 돌린다.

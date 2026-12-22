# [향후] kor-travel-forest 등록과 n150 배포

- **상태**: 제안. 구현하지 않았다. 소유자가 n150 배포를 정했다(2026-12-22).
- **대상**: [kor-travel-forest](https://github.com/digitie/kor-travel-forest). 숲·산 데이터를 맡을 새 앱이며 transport를 복사해 시작했다.

## 먼저 끝나야 하는 것

1. forest의 가져오기 PR(#1)과 정리 PR이 병합된다. 정리 PR은 주차·EV를 지우고 유가 공개 웹앱의 이름을 forest로 바꾼다.
2. forest의 숲·산 수집기가 하나 이상 동작한다. 그 전에 배포하면 transport와 같은 교통 데이터를 n150에서 한 번 더 수집하게 되어 제공자 호출 한도를 두 배로 쓴다. 그래서 첫 수집기가 동작한 뒤에 배포하고, 배포할 때 남아 있는 교통 수집 스케줄은 모두 끈다.
3. Common의 소비자 등록(T-515)은 배포를 막지 않는다.

## n150 여유 (2026-12-22 02:39 UTC 실측)

| 항목 | 값 | 판단 |
|---|---|---|
| 메모리 | 전체 14.9GB, 사용 가능 9.0GB | 여유가 있다. 앱 넷에 상한을 둔다 |
| 디스크 | 466GB 중 160GB 여유 | 이미지와 DB에 충분하다. 이미지는 최신 5개만 남긴다 |
| CPU | 4코어, 부하 0.3 | Map의 월간 산림 수집과 겹치지 않게 시각을 나눈다 |
| PostgreSQL | 공용 `11000`, 18.6 + PostGIS 3.6 | forest의 시험 버전(18)과 맞는다 |
| DB 연결 | `max_connections` 100 | [접속 예산](../pg-connection-budget.md)에서 이미 과다 약정이다. pool을 작게 시작한다 |

## 포트 제안

forest의 compose는 아직 transport와 같은 포트를 쓴다. 등록 전에 바꿔야 한다. 새 대역 `13000-13099`를 제안한다. 소유자가 조사 결과를 보고 정한다. [포트 정책](../ports.md)의 표에 없고, 조사 시점(2026-12-22)에 n150과 odroid 어느 쪽에서도 듣는 프로세스가 없었다. 여덟 저장소의 설정에서도 이 대역을 운영에 쓰는 곳은 없다. Common의 화면 시험이 개발 PC에서 `13010`을 잠깐 쓸 뿐이다. `12000`대는 배정됐거나 예외로 쓰이는 자리가 많다. forest의 compose 파일들은 아직 transport의 값(`14001`번대와 odroid의 `12301`~`12310`)을 그대로 갖고 있다.

| 용도 | 포트 | 공개 |
|---|---:|---|
| API gateway | `13001` | `forest-api` 도메인 |
| Backend | `13002` | loopback |
| Dagster 코드 서버(gRPC) | `13003` | loopback |
| Valkey(쓸 때만) | `13004` | loopback |
| 관리 웹 | `13005` | 관리 도메인 |
| 공개 웹 gateway / 웹 | `13006` / `13007` | `forest` 도메인 / loopback |

## 할 일

### 등록

- [ ] `docs/ports.md`를 실제와 맞춘다. 표에는 transport가 `14001`~`14005`, weather가 `14101`~`14107`로 적혀 있지만 odroid에서는 transport `12301`~`12310`, weather `12201`~`12206`을 쓴다. 서버별 값을 나눠 적는다.

- [ ] `docs/ports.md`에 대역을 배정하고 forest의 compose 기본값을 맞춘다(forest PR).
- [ ] `config/docker-targets.yml`에 forest 서비스와 대상, `n150` 묶음을 더한다. 외부 compose 프로젝트 방식과 Manager가 직접 갖는 방식 중 하나를 고른다. transport처럼 **외부 프로젝트로 두고 `service_releases`로 배포하는 쪽을 권한다.** 앱의 compose를 두 저장소에 중복해서 두지 않기 때문이다.
- [ ] transport 이름으로 고정된 코드를 확인한다. `service_release_core_candidate.py`, `transport_runtime.py`, `transport_core_state.py`, `transport_metrics_admission.py`, `transport_listener.py`가 앱 이름을 직접 다룬다. 이름만 바꿔 복사하지 말고 공통으로 쓸 수 있는 부분은 매개변수로 바꾼다. forest 전용으로 필요한 것만 더한다.
- [ ] `ktdctl service-release`가 n150에서도 외부 프로젝트를 다룰 수 있는지 확인한다. 지금 transport는 odroid에서만 이 경로를 쓴다.

### 데이터베이스

- [ ] 공용 PostgreSQL에 `kor_travel_forest` DB와 migration·실행·지표 역할을 나눠 만든다. [온보딩 절차](../shared-postgres-onboarding.md)와 [역할 분리](../runtime-db-roles.md)를 따른다.
- [ ] 접속 예산표에 forest를 더한다. API 5+5, 코드 서버 2+2, 운영 콘솔 5로 시작한다. n150 `max_connections` 상향 결정과 함께 본다.
- [ ] DB 백업 대상과 복원 시험을 더한다.

### 공용 Dagster

- [ ] workspace에 `kor-travel-forest` 위치(`13003`)를 더하고, 동시 실행 몫과 [대기열 예산](../dagster-queue-budget.md)을 정한다. Map의 산림 수집이 forest로 옮겨 오는 동안 두 곳이 같은 제공자를 동시에 부르지 않게 한다.
- [ ] plane 감시와 `config/plane-watchdog.yml`에 더한다.

### 비밀값과 공개 주소

- [ ] 숲·산 제공자 키, 관리자 비밀번호 해시, 서비스 토큰, `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`를 n150 `.env`에 둔다. transport의 키를 복사하지 않고 새로 만든다. 값은 소유자가 직접 넣는다.
- [ ] 소유자: `forest`, `forest-api`, 관리 도메인의 DNS와 HAProxy 연결. 운영 콘솔의 실시간 연결을 위해 API 쪽 `timeout tunnel`을 60초 이상으로 둔다.

### 배포와 확인

- [ ] 이미지는 개발 PC에서 amd64로 빌드해 파일로 옮긴다. transport는 지금까지 odroid의 arm64로만 운영했으므로 **amd64 실행을 처음 확인하는 것**이다. GDAL과 Playwright를 특히 본다.
- [ ] 불러올 때 디스크 부하가 90%를 넘은 적이 있다(2026-12-18). 속도를 제한하고 서비스 응답을 전후로 확인한다.
- [ ] 지표 수집 대상과 경보 규칙을 더한다. transport 규칙을 그대로 두면 없는 유가·주차 지표로 잘못 울리므로 forest에 남은 수집만 남긴다.
- [ ] 관리 화면(대시보드, 백업, 로그)에 forest가 나오는지 확인한다.
- [ ] 되돌리는 방법을 연습한다. 새 앱이라 이전 이미지가 없으므로 첫 배포의 되돌리기는 대상을 내리고 스케줄을 끄는 것이다.

## 완료 기준

- `ktdctl targets validate`와 `pin verify`가 통과하고, forest의 상태 확인·로그인·Dagster 위치가 정상이다.
- 다른 n150 서비스의 응답과 DB 연결이 배포 전과 같은 수준이다.
- transport와 같은 제공자를 두 곳에서 수집하지 않는다.
- 백업에서 복원이 된다.

## 정한 것 (소유자, 2026-12-22)

1. **첫 배포 시점**: forest의 숲·산 수집기가 하나 이상 동작한 뒤에 한다. 교통 수집이 남은 빈 앱을 먼저 띄우지 않는다.
2. **공개 웹**: 산림 화면으로 바뀐 뒤에 공개 도메인을 연결한다. 유가 화면은 공개하지 않는다.

## 아직 정하지 않은 것

- **포트 대역**: `13000-13099`를 제안했다.

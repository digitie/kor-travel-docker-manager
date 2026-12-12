# cAdvisor 관측 비용 설정

통합 정산: 최신 main #517의 canonical 수집 주기는 `${CADVISOR_HOUSEKEEPING_INTERVAL:-15s}`이며 제외14집합·단일 flag를 유지한다. 아래 30초와 초기10집합은 #515 당시의 source/운영 관측 이력이며 이번 PR513 main merge에서 재도입하지 않는다.


## 최종 범위

기존 `--logtostderr`·`--docker_only=true`·port 보간 인자는 그대로 두고
`--housekeeping_interval=30s`와 다음 `--disable_metrics`를 명시한다.

`percpu,sched,tcp,udp,disk,diskIO,hugetlb,referenced_memory,cpu_topology,resctrl,memory_numa,advtcp,process,cpuset`

CPU 우선 요구에 따라 10~15초 예시보다 확인 빈도가 낮은 기존30초를 유지한다.
다른 서비스·healthcheck·resources·이미지·SDK는 변경하지 않는다. canonical
healthcheck는 원래의 port12103 보간과 `/healthz`를 그대로 유지한다.

## 기본 off 보존과 적용 단계

초기1016c3c는 운영자가 확인한10항목을 source에 그대로 지속화했다. 그러나
`disable_metrics`는 기본집합에 추가하는 옵션이 아니라 전체집합을 교체한다.
v0.52.1의 기본off11개 중 빠졌던 `memory_numa,advtcp,process,cpuset`을 뒤에
추가해 최종14개로 보강했다. 기존10항목과 기본off11개를 모두 보존하는 합집합이다.
[공식 기본집합](https://github.com/google/cadvisor/blob/v0.52.1/cmd/cadvisor.go#L74-L94),
[Set의 교체 동작](https://github.com/google/cadvisor/blob/v0.52.1/container/factory.go#L132-L144).

따라서 초기10항목 단계의 '현재runtime과 같으므로 재시작 불필요'는 **최종14항목
적용에는 해당하지 않는다**. 실제 기존runtime10→최종14 변경은 root가 실제binary
버전·지원항목을 확인한 뒤 수행한다. root 계획은 실제health URL12103 정합과 함께
단1회 clone/recreate로 적용하는 것이며 agent는 source만 작성한다. 실제Config,
설정별CPU, 재생성성공은 별도 운영 증거이며 이 source 결과로 성공 처리하지 않는다.

## 관측 해석

개별 host systemd 추적 제한과 root aggregate 관측은 같은 의미가 아니다.
`docker_only=true`를 root aggregate CPU가 반드시0이라는 주장으로 해석하지 않는다.
기본 동적 housekeeping은 true/max60초이며, `30s` 하나가 모든 관측을 고정30초로
만들거나 exporter의 전체 CPU를0으로 보장하지 않는다.
[공식 동적 주기 기본값](https://github.com/google/cadvisor/blob/v0.52.1/manager/manager.go#L61-L64).
제외한 metric family는 이 구성에서 관측할 수 없다는 제한을 남긴다.

## 실제 source 검증

초기 정책은 변경 전2FAIL→관련25PASS/291deselect/5.83초였다. 최종 기본off
보존 회귀는 초기10항목에서1FAIL/2PASS를 보존했고, 보강 후 관련26PASS/
291deselect/5.89초였다. Ruff와 diff 공백 검사도 통과했다. 자체음성4변형은
제품 테스트 수에 합산하지 않는다.

전체 Compose의 효과는 두 인자만 추가됐고 cAdvisor 다른키와 다른서비스는 동일하다.
source원문도 두 인자·관련주석 외 기존줄은 그대로다. 전체 backend suite와
frontend검증은 재실행하지 않았고 frontend tree는 기준main과 같다.
실제 SDK/Docker/DB/provider/SSH/socket/private/운영은 agent가 실행·열람하지 않았다.
두 독립리뷰·새CI·merge·root 운영지원확인/적용/CPU측정은 후속이며,
초기 startup이나 source검증만으로 CPU 개선을 확정하지 않는다.


## 병합 시 중복 옵션 방지

다른 변경과 합칠 때 housekeeping_interval과 disable_metrics는 각각 한 번만
선언한다. 뒤쪽에 이전 15초/10개 옵션이 남으면 실행 시 앞의 30초/14개를 덮는다.
기존 중복 옵션 회귀는 그대로 유지한다. 최신 main #517은 수집 주기 env를 소비하며 기본값은 15초다. 앞의 env 예시 제거는 #515 당시 이력이다.

## 2026-12-12 — 컨테이너 label 제거·cAdvisor scrape 30초(I1)

odroid에서 `kor-travel-cadvisor` 62.6%라는 `docker stats` 한 장이 보고됐다(4코어, load 7~17). 읽기 전용 실측과 적용 결과다.

**원인.** 62.6%는 순간값이다. 평균은 한 코어의 약 7%(호스트의 1.75%)다 — cgroup `cpu.stat` 5초 간격 307초 6.98%,
중앙 Prometheus `rate(container_cpu_usage_seconds_total[30m])` 0.070·`[6h]` 0.070코어. 5초 창 p50 1.26%·p90 20.2%로, 15초 scrape마다
1초쯤 한 코어를 쓰는 모양이다. scrape 하나가 무거웠다: `/metrics` **3.68 MB**, sample은 1,445개뿐(series당 약 2.5 KB) —
cAdvisor 기본값(`--store_container_labels=true`)이 Docker label **전부**를 `container_label_*`로 모든 series에 붙인다. series당 label
44개(compose config hash·image digest·`depends_on`·config_files 경로·OCI 설명문 410자 등). 직렬화 1.01초, 중앙 scrape 평균 1.26초(1시간)·
최근 1.73초. housekeeping은 이미 30초·`docker_only`·끄는 목록 14개였고 cgroup은 101개라 housekeeping 쪽이 원인이 아니다.

**변경.** (1) `--store_container_labels=false` + `--whitelisted_container_labels=com.docker.compose.project,com.docker.compose.service` —
`name`·`image`·`id` label과 묶음용 compose 두 label만 남는다. (2) registry `cadvisor.metrics_interval: 30s` → 파생 Prometheus job
`scrape_interval: 30s`. scrape마다 `/metrics` 전체를 직렬화하므로 횟수를 반으로 줄인다 — 컨테이너 수치를 쓰는 rule·대시보드가 없어
30초 해상도로 충분하다. housekeeping과는 따로 정한 값이다: 지금 odroid 임시 stack은 30초라 15초 scrape가 같은 값을 두 번 읽었지만,
n150 Manager compose 기본은 소유자 지시대로 15초이고 T-OPS-01b로 odroid가 Manager cAdvisor로 넘어가면 odroid도 15초가 된다.

**소비자 확인.** `container_label_*`나 cAdvisor 메트릭을 읽는 rule·대시보드·plane watchdog 질의가 없다 — `config/prometheus/rules/`는
weather 규칙뿐(`container_` 0건), Grafana에는 datasource만 있고 Manager UI의 컨테이너 수치는 Docker stats API에서 온다(중앙 Prometheus
`/api/v1/rules`에도 `container_` 질의 없음). 메트릭 family·sample 수는 그대로다(1,445).

| odroid (2026-12-12 UTC) | 전 | 후 | 변화 |
| --- | --- | --- | --- |
| `/metrics` 크기 | 3,677,807 B | 567,961 B | −84.6% |
| `/metrics` 응답(호스트에서 curl) | 1.010초 | 0.189초 | −81% |
| 중앙 scrape 소요(`scrape_duration_seconds`) 평균 / p50 / p90 — 전: 02:24 이전 1시간, 후: 이후 45분 | 1.36 / 1.28 / 1.97초 | 0.42 / 0.36 / 0.65초 | 평균 −69%, p50 −72% |
| 같은 지표 최대(후는 load 22 구간 포함) | — | 4.68초 | 적용 직후 단일 표본 0.19~0.23초는 대표값이 아니다 |
| cAdvisor CPU 평균(cgroup, 5초×60) | 6.98% | 1.64% | −76.5% |
| 5초 창 p50 / p90 / 최대 | 1.26 / 20.2 / 21.6% | 0.86 / 4.07 / 4.81% | |
| 같은 창 load average 평균 | 12.4 | 15.1(부하는 더 높았다) | |

scrape 30초(n150 Prometheus 재생성 뒤)는 위 "후"에서 scrape 횟수를 다시 반으로 줄인다 — 아직 적용 전이다(아래).

**적용 위치.** odroid cAdvisor는 Manager compose가 아니라 호스트 파일 `/opt/kor-travel-odroid/compose-mon.yml`(project
`kor-travel-odroid-monitoring`, T-OPS-01b가 회수할 임시 stack)이다. 2026-12-12 02:24 UTC에 그 파일에 같은 두 flag를 넣고 cadvisor만
재생성했다(백업 `compose-mon.yml.bak-i1-cadvlabels-20261212T022406Z`, `config -q` 통과, `--dry-run`이 cadvisor 하나만 Recreate,
`up -d --no-deps --pull never cadvisor`; node-exporter StartedAt 불변, healthy). 되돌리기:
`sudo cp -p /opt/kor-travel-odroid/compose-mon.yml.bak-i1-cadvlabels-20261212T022406Z /opt/kor-travel-odroid/compose-mon.yml &&
sudo docker compose -p kor-travel-odroid-monitoring -f /opt/kor-travel-odroid/compose-mon.yml up -d --no-deps --pull never cadvisor`.
n150 cAdvisor와 중앙 Prometheus는 Manager compose다 — 이 PR 머지 뒤 Manager release를 설치하고 `cadvisor`·`prometheus` 두 서비스만
재생성한다(Codex 몫; n150은 이 작업에서 읽기 전용).

**함께 본 것(고치지 않음).** n150 cAdvisor는 컨테이너 series를 내지 못한다(sample 360, root·machine뿐) — `/var/lib/docker` mount를 뺀
뒤(`docker-management.md`) housekeeping마다 컨테이너별 `failed to identify the read-write layer ID` 오류다(03:09 UTC 기준 10분에 230건 —
리뷰 측정 약 257건/10분; 로그 양·재시도 비용도 후속 범위). 넣으면 C6c system bind 허용 목록
(`_CANDIDATE_ALLOWED_SYSTEM_BINDS`)과 금지 목록을 함께 바꿔야 하는 보안 경계라 별도 task로 남긴다 — 지금 소비자가 없어 기능 손실은 없다.

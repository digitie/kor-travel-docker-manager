# 2026-12-11 odroid 메모리 배분·상태 점검 비용 감사

읽기 전용 실측(odroid, 2026-12-11 13:48~14:00 KST 무렵, 통계 초기화 2026-11-17). 운영에는 아무것도 바꾸지 않았다. 이 문서는
공용 PostgreSQL 메모리(가)와 Python을 띄우는 상태 점검(다)을 다룬다. Dagster 큐(나)는
[dagster-queue-budget.md](../dagster-queue-budget.md) 2026-12-11 절이 정본이다.

> **관측 당시 호스트는 비정상적으로 포화돼 있었다**: load average 356~368(4코어), `vmstat` r 221~379·sy 54~62%·id 0. 아래 상태 점검
> 소요 시간은 그 상태의 값이다. 원인은 이 감사의 범위 밖이다(운영 담당 확인 필요).

## 가. 공용 PostgreSQL 메모리

**호스트.** RAM 7,675 MiB, used 6,105 / buff·cache 2,401 / available 1,570, swap 2,033 / 4,095 MiB 사용. 53일 누적 swap-in 6,671만
페이지(약 254 GiB, 하루 약 4.8 GiB) — swap이 상시 오간다. 컨테이너별 swap(VmSwap 합): weather code-server 313 MB, weather API 122 MB,
공용 PG 102 MB, geo API 44 MB, daemon 17 MB.

| 컨테이너 | 사용 / 상한 | memswap |
| --- | --- | --- |
| kor-travel-shared-postgres | 1.10 GiB / 3 GiB | 3 GiB |
| transport code-server | 1.42 GiB / 2.5 GiB | 2.5 GiB |
| weather code-server | 1.32 GiB / 2.5 GiB | **5 GiB** |
| weather API | 491 MiB / 없음 | 없음 |
| geo API | 133 MiB / 1.5 GiB | **3 GiB** |
| transport backend | 256 MiB / 512 MiB | 512 MiB |
| daemon·webserver·그 밖 | 각 200 MiB 미만 | — |

**공용 PG(현재 `shared_buffers=768MB`, `effective_cache_size=2GB`, `work_mem=16MB`, `maintenance_work_mem=256MB`, `mem_limit 3g`).**

- cgroup: anon 157 MiB, shmem 791 MiB(= shared buffers), file(page cache) 946 MiB. `memory.peak` 3,222,827,008 B = 상한 3 GiB —
  상한에 닿는 것은 page cache가 차서이고, 상한에서 cache가 회수된다(OOM 없음).
- DB 크기와 shared buffer 적중률: weather 64 GB 93.99%, transport 49 GB 93.75%, geo 46 GB 93.65%, dagster_shared 1.8 GB 98.34%.
  데이터 160 GB에 RAM 7.5 GB라 작업 집합이 어떤 배분으로도 메모리에 들어가지 않는다.
- 쓰기: background writer가 쓴 buffer 3.86억 > checkpointer 0.23억, client backend 자신의 쓰기 0.19억 — dirty buffer 상당수가 eviction
  경로로 나간다.
- temp(work_mem 넘침): `pg_stat_database` weather 392 파일·47 GB, transport 103 파일·3.9 GB(24일). `pg_stat_statements`의 temp는
  transport 질의 하나 466 MB(호출당 0.4 MB)뿐이다 — 문장당 넘침은 작고, 큰 temp는 문장 통계 밖(유지보수·인덱스 생성 등)이다.
- 연결: 39개(활성 2, idle in transaction 3).

**판단 — 값을 바꾸지 않는다.**

- `shared_buffers`를 올리면 shmem이 늘고 그만큼 page cache와 다른 컨테이너 몫이 준다. shmem은 회수되지 않고 swap으로만 밀려나므로
  이미 swap이 오가는 호스트에서는 손해다. 768 MB(RAM의 약 10%)를 유지한다. 내릴 근거도 없다(적중률 94%, eviction 쓰기는 쓰기
  작업 집합 탓이다).
- `effective_cache_size 2GB`: shared buffers 0.77 GiB + PG cgroup page cache 약 0.95 GiB ≈ 1.7 GiB, 호스트 buff·cache 2.3 GiB — 2GB는 실제 범위 안이다.
- `work_mem 16MB`: 문장당 넘침이 0.4 MB 수준이라 올릴 이득이 없고, 연결·병렬 worker마다 곱해지는 위험만 는다.
- `mem_limit 3g`: 사용 1.1 GiB + cache. 올리면 다른 컨테이너 cache를 빼앗고, 내리면 PG cache가 준다. 유지.
- 메모리 압박의 원천은 Python 프로세스(weather·transport code-server 합 2.7 GiB, run worker 포함)와 전체 상한 합이 RAM을 넘는
  overcommit이다. PG 쪽 튜닝으로 풀 문제가 아니다.

**호스트 compose 쪽 확인 거리(Codex·소유자, 이 저장소 밖).** ADR-58 결정 8 ⅳ는 "`mem_limit`가 있으면 `memswap_limit == mem_limit`"인데
다음은 memswap이 mem_limit의 2배다 — swap이 상한 밖으로 새는 자리다.

| 컨테이너 | mem_limit / memswap |
| --- | --- |
| weather code-server | 2.5g / 5g |
| geo API | 1.5g / 3g |
| geo UI | 512m / 1g |
| rustfs | 512m / 1g |
| cAdvisor | 256m / 512m |
| node-exporter | 128m / 256m |
| `buildx_buildkit_codex-transport104-bounded0` | 1.5g / 3g |
| `buildx_buildkit_harvey-tr-m4b-20261113-809aedb00` | 2g / 3g |

끝의 두 buildx builder는 **빌드가 끝난 뒤 남아 돌고 있는** 컨테이너다(사용 11~45 MiB). 상한만큼 잡지는 않지만 지워도 되는지 만든 쪽(Codex·
transport 빌드)에 확인한다 — 운영 박스는 빌드하지 않는다는 ADR-67과도 어긋난다. 맞추면 swap 대신 OOM kill이 되므로
(weather code-server는 run worker가 같은 컨테이너다) weather code-server·geo API는 값과 함께 소유자가 정한다. 작은 넷(geo UI·rustfs·
cAdvisor·node-exporter)은 사용량이 상한보다 훨씬 작아 맞춰도 위험이 낮다. `.env.example`의 odroid 예시 `KTDM_PG_MEM_LIMIT=4g`와 달리
실제는 3g다(호스트 compose 리터럴).

## 다. Python을 띄우는 상태 점검

Docker는 점검마다 컨테이너 안에서 프로세스를 새로 띄운다. Python 점검은 인터프리터 기동과 import가 한 번씩이다.

| 컨테이너 | 점검 | 간격 | 정의 위치 | 관측 소요(포화 중) | wget/curl |
| --- | --- | --- | --- | --- | --- |
| transport backend | `python -m kortravelcommon.http_health` | 30s | transport 저장소 compose | 3.8~5.9초 | curl |
| transport code-server | 인라인 Python(gRPC 점검 + orphan reaper) | 90s | transport 저장소 compose | 13~25초, 시간 초과 | — |
| geo API | `python -m kortravelcommon.http_health` | 30s | `kor-travel-odroid` project(stdin 렌더, geo 배포) | 2.3~5.5초 | wget·curl |
| geo code-server | `python -m kortravelcommon.grpc_health` | 90s | 같음 | 3~13초, 실패 섞임 | 없음 |
| weather API | `python -m kortravelcommon.http_health` | 90s | `/opt/kor-travel-odroid/compose.yml` | 0.8~2.9초 | 없음 |
| weather code-server | `python -m kortravelcommon.grpc_health` | 90s | 같음 | 9~13초, 실패 섞임 | 없음 |
| 공용 daemon | 인라인 Python + `dagster-daemon liveness-check` | 360s | **Manager 렌더**(`/opt/kor-travel-docker-manager`) | 10~61초 | 없음 |
| 공용 webserver | 인라인 Python(digest·GraphQL workspace) | 90s | **Manager 렌더** | 4.7~6.8초 | 없음 |

Node를 띄우는 점검도 있다: transport frontend 30s, admin-web·fuel-web 45s, geo UI 30s.

Python 점검은 합쳐 분당 약 7.5회다(30초 2개 = 4회, 90초 5개 = 3.3회, 360초 1개). Node 점검이 분당 약 6.7회 더 있다.

**Manager 렌더(daemon·webserver)는 바꾸지 않는다.** 두 이미지에 wget·curl이 없고, 점검이 확인하는 것(마운트 파일 digest가 생성 때와
같은지, code-server가 SERVING인지, workspace가 실렸는지와 code-server의 dagster 버전 상한)은 HTTP 200 한 줄로 대신할 수 없다. 간격도
이미 daemon 360초·webserver 90초로 늘려 놓았다([daemon-health-cadence.md](../daemon-health-cadence.md), [health-cadence.md](../health-cadence.md)).
둘이 Python 점검 가운데 차지하는 몫은 분당 약 0.8회다.

**각 저장소에 넘길 것(이 저장소에서 고치지 않는다).**

1. geo(odroid 배포 렌더): geo API 점검 30초를 이미지에 있는 `curl -fsS --max-time 4 http://127.0.0.1:12501/v1/healthz`로 바꾸거나
   90초로 — Python 점검 가운데 가장 잦은 둘 중 하나다.
2. transport 저장소: backend 점검 30초를 이미지의 `curl`로 바꾸거나 90초로. code-server 점검은 orphan reaper를 겸하므로 모양은 두고,
   포화 때 13~25초로 시간 초과가 나는 것은 점검 비용보다 호스트 포화의 증상이다.
3. weather(`/opt/kor-travel-odroid/compose.yml`): API·code-server 모두 90초다. 이미지에 wget·curl이 없어 바꿀 만한 것이 없다.
4. 호스트 compose의 10초 점검(공용 PG `pg_isready`, RustFS `curl`, weather Valkey `valkey-cli`)은 Python은 아니지만 분당 18회 exec다 —
   Manager 정본은 PG·RustFS 30초다([health-cadence.md](../health-cadence.md) 2026-12-03, 배포 담당 몫).

## 2026-12-12 후속 — memswap·buildx 재실측(I1)

02:05~02:30 UTC 재실측. odroid는 **cgroup v2**다(위 표의 "memswap"은 Docker `HostConfig.MemorySwap` 값이었다 — 실제 효과는
`memory.swap.max`). 호스트 RAM 7,675 MiB: used 4,945 / buff·cache 3,545 / available 2,729, swap 866 / 4,095 MiB(어제 2,033).

**memswap — 이미 맞춰져 있다(조치 없음).** 감사의 여섯 컨테이너는 모두 `memswap_limit == mem_limit`이고 cgroup `memory.swap.max=0`이다.
호스트 파일 `compose.yml`(01:49 수정, geo API `1536m/1536m`·geo UI `512m/512m`·rustfs `512m/512m`·weather cs `2560m/2560m`)과
`compose-mon.yml`(00:52 수정, cAdvisor `256m/256m`·node-exporter `128m/128m`)이 그렇다(Codex 2026-12-12 반영으로 보인다). geo API·geo UI는
stdin 렌더(config_files `-`)지만 실행 중 값이 같다. 전에 swap으로 나간 페이지는 남는다(geo API 117 MiB·geo UI 39 MiB) — swap.max=0은
이미 나간 페이지를 되돌리지 않는다.

| 컨테이너 | 상한(mem = memswap) | 현재 | cgroup peak | anon | 제안 |
| --- | --- | --- | --- | --- | --- |
| weather code-server | 2560m | 824 MiB | 1,255 MiB(23:17 시작 뒤, `kma_short_forecast_job` 실행 중) | 721 MiB | 유지 — peak 대비 2배 미만이고 run worker가 같은 컨테이너라 줄이면 OOM이 run FAILURE다 |
| geo API | 1536m | 156 MiB | 197 MiB | 134 MiB | 유지(512m까지 줄일 수 있으나 상한은 예약이 아니라 메모리가 늘지 않는다) |
| geo UI | 512m | 78 MiB | 160 MiB | 57 MiB | 유지 |
| rustfs | 512m | 41 MiB | 89 MiB | 17 MiB | 유지 |
| cAdvisor | 256m | 34 MiB | 50 MiB | 23 MiB | 유지(label 제거 뒤 더 작다) |
| node-exporter | 128m | 15 MiB | 19 MiB | 9 MiB | 유지 |

상한을 더 깎아도 실제 메모리는 늘지 않는다(cgroup 상한은 예약이 아니다). 압박은 **상한이 없는** 컨테이너에서 온다: geo code-server
(peak 2,086 MiB·swap 최대 424 MiB, `max/max`), weather API(396 MiB, swap 36 MiB), weather web(swap 83 MiB). ADR-58 결정 8 ⅱ의 geo cs
`2g`는 아직 odroid 실행에 없다 — geo 배포 렌더(stdin) 몫이고 peak가 2 GiB를 넘어 그대로 걸면 geo run이 OOM될 수 있다(file cache 포함 peak라
anon 기준 재측정 뒤 결정, geo·소유자 몫).

**transport 컨테이너 불일치(transport 저장소 몫).** transport code-server·backend·frontend·fuel-web·fuel gateway는 `HostConfig.MemorySwap`이
`Memory`와 같은데 cgroup `memory.swap.max=max`다 — 실제로는 swap이 상한 밖으로 샌다(backend 68 MiB·fuel-web 50 MiB·code-server 36 MiB가
swap에 있다). transport ADR-014 재생성 때 확인할 일이다.

**buildx — 컨테이너는 이미 없었다.** 감사의 `buildx_buildkit_*` 두 컨테이너는 00:51 UTC 무렵 지워져 있었다. 남은 것은 builder 메타데이터
셋(digitie `codex-transport104-bounded`·`codex-vadahub-bounded`, root `kt-ops-20261024` — 모두 컨테이너 없음)과 고아 state volume 둘(99 MB·235 MB,
사용 컨테이너 0)이었다. 빌드 프로세스·buildkit 컨테이너 0을 확인한 뒤 02:25 UTC에 지웠다: 메타데이터 백업
`/home/digitie/buildx-backup-i1-20261212T022508Z/` → `docker buildx rm` 셋 → `docker volume rm` 둘. `default`(docker driver) builder만 남고,
그 build cache 63.76 GB(reclaimable)는 Codex 빌드가 쓰므로 건드리지 않았다. digitie의 `~/.docker/buildx/activity/`에 root 소유 파일이 있어
`docker buildx ls`가 permission denied였다 — `chown digitie`로 고쳤다(sudo로 `HOME`을 넘긴 buildx 실행이 남긴 것으로 보인다). 되돌리기:
메타데이터는 백업 파일을 `instances/`로 복사, volume은 build cache라 다시 빌드하면 생긴다.

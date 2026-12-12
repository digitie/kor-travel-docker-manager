# memswap = 상한 + 1m — systemd cgroup driver에서 `memswap == mem`이 swap을 끄지 못하는 이유

ADR-58 결정 8 ⅳ의 정본 근거다(2026-12-12 정정, T-MGR-MEMSWAP-SYSTEMD). 규칙: **`mem_limit`가 있는 서비스마다
`memswap_limit = mem_limit + 1m`**, 상한 없음이면 둘 다 `0`. Manager는 렌더한(보간이 끝난) compose 문서에서 이 관계를 검사하고
어긋나면 `ComposeCandidateContractError`로 거부한다(`backend/src/kor_travel_docker_manager/services/memswap_policy.py`,
`compose_service._resolve_compose_candidate_unlocked`).

## 1. 증상(2026-12-12 odroid)

종전 규칙 `memswap_limit == mem_limit`(swap 0)를 따른 컨테이너가 실제로는 swap을 썼다.

- 처음부터 `memswap == mem`으로 **만든** 컨테이너(공용 PG 01:49 재생성, I1 cAdvisor 02:24, weather valkey, transport 다섯):
  `memory.swap.max = max`(무제한). 공용 PG swap 55 MiB.
- 2배 swap(Docker 기본)으로 만든 뒤 `docker update --memory-swap <mem>`으로 HostConfig만 `== mem`이 된 컨테이너(node-exporter·rustfs·
  geo API·geo UI·weather code-server): `memory.swap.max = mem`. geo API swap 117 MiB.
- 같은 날 02:05에는 앞의 것들이 `memory.swap.max = 0`으로 읽혔다 — 02:54:47·02:54:51 UTC `manager-maintenance-686.service`의
  `systemctl daemon-reload` 두 번 뒤 위 값으로 돌아갔다.

환경: odroid Docker 29.1.3·runc 1.4.0·systemd cgroup driver·cgroup v2·kernel 7.0. n150 Docker 29.6.1·runc 1.3.6·systemd driver도 같다
(`memswap == mem`인 map API·PinVi API·map valkey가 `swap.max = max`). n150은 swap 장치가 없어 지금은 효과가 없다.

## 2. 원인

systemd cgroup driver에서 runc는 메모리 상한을 systemd scope(`docker-<id>.scope`) 속성 `MemoryMax`·`MemorySwapMax`로 걸고, cgroup
파일에도 직접 쓴다. cgroup v2의 `memory.swap.max`는 `memswap - mem`이라 `memswap == mem`이면 0인데, runc의 systemd 경로는 0을
"설정 안 함"으로 보고 `MemorySwapMax`를 넘기지 않는다 — scope 속성은 기본 `infinity`로 남고, 0은 cgroup 파일에만 들어간다. systemd가
unit 속성을 다시 적용하면(`systemctl daemon-reload`, `systemctl set-property`, 재시작 등) cgroup 파일은 scope 속성값(`max`)으로
돌아간다. `docker update --memory-swap <mem>`도 같은 경로라 cgroup 파일만 0이 되고 scope 속성은 생성 때 값(2배로 만든 컨테이너면 mem)이
남는다. `--memory-swappiness`는 cgroup v2에 없다(무시).

1 MiB는 0이 아니므로 `MemorySwapMax=1048576`으로 scope 속성에 실리고 재적용에도 남는다. swap 1 MiB는 OOM 경계에 사실상 영향이 없다.

## 3. 일회용 컨테이너 재현(odroid, 2026-12-12 03:00 UTC 무렵)

`prom/node-exporter:v1.8.2` 이미지, `--entrypoint sleep`, `--network none`, `--pull never`. 재적용은 그 일회용 scope 하나에만
`systemctl set-property --runtime docker-<id>.scope CPUWeight=100`(daemon-reload가 모든 unit에 하는 일과 같다). 10개 모두 지웠다.

| `--memory 64m` + | 시작 `memory.swap.max` | scope `MemorySwapMax` | systemd 재적용 뒤 |
| --- | --- | --- | --- |
| `--memory-swap 64m`(== mem) | 0 | infinity | **max** |
| `--memory-swap 64m --memory-swappiness 0` | 0 | infinity | (재적용 미실행 — 속성이 같아 같은 결과) |
| 미지정(기본 2배) | 64m | 64m | 64m |
| `--memory-swap 128m` | 64m | 64m | 64m |
| `--memory-swap 65m`(mem + 1m) | 1m | 1m | **1m 유지** |
| 128m로 만든 뒤 `docker update --memory-swap 64m` | 0 | 64m | 64m로 복귀 |
| 128m로 만든 뒤 `docker update --memory-swap 65m` | 1m | 1m | **1m 유지** |

마지막 줄이 재생성 없는 처방이다 — `docker update --memory <m> --memory-swap <m+1m>`는 cgroup 파일과 scope 속성을 함께 바꾸고
컨테이너를 재시작하지 않는다(run worker를 죽이지 않는다). 이미 swap으로 나간 페이지는 상한을 바꿔도 남고, 읽히면서 돌아온다.

## 4. 저장소 반영

- `docker-compose.yml`: 호스트별 상한 다섯(PG·geo cs·weather cs·Map API·PinVi API)은 `KTDM_*_MEMSWAP_LIMIT` 변수 쌍 — 기본값
  `0`/`0`, `4g`/`4097m`, `1g`/`1025m`. 리터럴 상한(concierge cs `2g`→`2049m`, map valkey `1536m`→`1537m`)도 같은 규칙. concierge cs는
  종전에 memswap이 없었다(n150 swap 장치 없음 — 지금 효과 없음).
- `.env.example`: 변수 쌍과 odroid 예시.
- 시험: `test_postgres_host_tuning.py`(변수 쌍·기본값 렌더·판정 표), `test_map_valkey_service.py`, `test_pinned_runtime_rebuild.py`
  (렌더 문서가 규칙을 어기면 해석 단계에서 거부 — memswap 누락·`== mem`), 실제 `docker compose config` 렌더에 같은 검사(Docker 없으면 건너뜀).
- **이전 주의**: 예전처럼 `KTDM_*_MEM_LIMIT`만 주던 호스트는 짝 변수를 함께 준다 — 상한을 끄려고 `..._MEM_LIMIT=0`만 두면 memswap 기본값
  (Map API·PinVi API `1025m`, weather cs `4097m`)이 남아 렌더 단계에서 거부된다(fail-close). `..._MEMSWAP_LIMIT=0`도 둔다.
- `deploy.resources.limits.memory`는 쓰지 않는다 — memswap 짝이 없어 Docker 기본 2배가 된다. 검사가 거부한다(예약 `reservations`는 무관).
- 운영 `.env`: 2026-12-12 현재 n150·odroid Manager root `.env` 모두 `KTDM_*_MEM(SWAP)_LIMIT`를 주지 않는다(기본값 사용). 상한을 주는 호스트는
  두 변수를 **함께** 준다 — 하나만 주면 Manager가 렌더 단계에서 거부한다.

## 5. 2026-12-12 odroid 적용(재생성 없음)

호스트 compose 두 파일을 백업하고(`/opt/kor-travel-odroid/compose.yml.bak-i1-memswap-20261212T034343Z`,
`compose-mon.yml.bak-i1-memswap-20261212T034343Z`) memswap을 상한 + 1m로 바꿨다(`config -q` 통과, 해당 서비스 config hash만 바뀜 — 다음 `up`이
그 서비스를 재생성하면 같은 값으로 만든다). 실행 중 컨테이너 13개는 `docker update --memory <m> --memory-swap <m+1m>`(03:44 UTC).

| 컨테이너 | 상한 | 전 `swap.max` / `MemorySwapMax` | 후 | 전 swap 사용 |
| --- | --- | --- | --- | --- |
| kor-travel-shared-postgres | 3g | max / infinity | 1m / 1m | 55.4 MiB |
| kor-travel-rustfs | 512m | 512m / 512m | 1m / 1m | 15.7 MiB |
| kor-travel-geo-api-latest | 1536m | 1536m / 1536m | 1m / 1m | 117.0 MiB |
| kor-travel-geo-ui-latest | 512m | 512m / 512m | 1m / 1m | 44.4 MiB |
| kor-travel-weather-valkey | 384m | max / infinity | 1m / 1m | 5.4 MiB |
| kor-travel-weather-dagster-code-server-latest | 2560m | 2560m / 2560m | 1m / 1m | 42.3 MiB |
| kor-travel-cadvisor | 256m | max / infinity | 1m / 1m | 5.6 MiB |
| kor-travel-node-exporter | 128m | 128m / 128m | 1m / 1m | 0.7 MiB |
| transport dagster-code-server | 2560m | 0 / infinity(03:34 재생성, 재적용 전) | 1m / 1m | 0 |
| transport backend | 512m | 0 / infinity | 1m / 1m | 0 |
| transport frontend | 384m | 0 / infinity | 1m / 1m | 0 |
| transport fuel-web | 512m | max / infinity | 1m / 1m | 50.8 MiB |
| transport fuel-api-gateway | 64m | max / infinity | 1m / 1m | 3.1 MiB |

StartedAt·RestartCount 13개 모두 불변, unhealthy·restarting 0. 호스트 swap 1,239 MiB(적용 직후 같음 — 나간 페이지는 남는다).
**04:12 UTC 후속**: weather code-server는 동시 진행된 weather 배포(`f20f8789`)가 새 컨테이너로 바꿨다 — 호스트 compose 편집이 살아남아 새 컨테이너도
`HostConfig.MemorySwap` = 2561m(상한 + 1m)로 만들어졌다. 04:19 UTC 읽기에서는 컨테이너가 생성만 되고 아직 돌지 않아(scope 없음, health 없음) cgroup 값을 읽을 수 없었다. 생성 값부터 `+1m`이라
시작하면 scope `MemorySwapMax`도 1M이어야 한다 — 그 배포가 끝난 뒤 `memory.swap.max`·`MemorySwapMax`를 한 번 더 읽는다. transport-admin 두 컨테이너는 여전히 상한이 없다(transport PR TM 몫).
geo API·geo UI는 geo 배포 렌더(stdin)가 만든 컨테이너다 — geo 배포가 다시 렌더할 때 같은 `+1m`을 써야 한다(geo·Codex 몫).

되돌리기: `sudo cp -p /opt/kor-travel-odroid/compose.yml.bak-i1-memswap-20261212T034343Z /opt/kor-travel-odroid/compose.yml`, 같은 방식으로
`compose-mon.yml`; 컨테이너는 `docker update --memory <m> --memory-swap <m×2> <이름>`(옛 2배 상태 — `== m`으로 되돌리면 위 버그 상태다).

## 6. transport 저장소(transport PR 몫)

`docker-compose.shared.yml`(backend `512m`→`513m`, dagster-code-server `2560m`→`2561m`, frontend `384m`→`385m`),
`docker-compose.fuel.yml`(fuel-api-gateway `64m`→`65m`, fuel-web `512m`→`513m`), `docker-compose.transport-admin.yml`(`64m`→`65m`, `512m`→`513m`)의
`memswap_limit`; `backend/tests/test_runtime_memory_contract.py`의 `memswap_limit == mem_limit` 단언과 `512m`/`1g` 거부 사례를
"memswap = 상한 + 1m"로; transport ADR-014의 같은 문장. 줄 번호는 이 문서 작성 때 로컬 checkout 기준이라 transport origin/main에서 다시 확인한다.
odroid의 transport-admin 두 컨테이너는 실행 중 상한이 없다(`HostConfig.Memory 0`) — 저장소 값과 다르다(transport 확인 거리).

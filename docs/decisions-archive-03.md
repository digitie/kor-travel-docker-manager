# DECISIONS 아카이브 03 — ADR-51~57

이 파일은 [`docs/decisions.md`](decisions.md)의 아카이브다(2026-12-12 분리). 번호 인덱스는 `decisions.md` 상단에 있다. 본문은 이동 당시 byte 그대로이며 아무 내용도 고치지 않는다 — superseded 표시 등 상태 변경은 `decisions.md`의 후속 ADR이 갖는다.

---

## ADR-51: 배포는 마이그레이션 전진이다 — 자동 리셋을 없애고, 재구축 상태기계와 봉인·신뢰 릴리스 결박을 걷어낸다

- 상태: accepted
- 날짜: 2026-09-26
- 결정자: 사용자(잃는 보장 목록 전체 승인, "마이그레이션 전진", 쌍 preflight 게이트 유지,
  M05 유지, rebuildable 유지, `--restart` 전 백업 강제 안 함), Claude
- 관련: ADR-50의 미해결 첫 항목을 푼다. ADR-34·39·46의 "데이터 보존 없음" 전제와 ADR-40의
  pinset 영구 차단 부분을 supersede한다. 건너편은 kor-travel-map ADR-102다. ADR-49는 결번으로
  둔다.

### 컨텍스트

pinned-runtime 재구축은 새 pinset마다 Map·PinVi DB를 지우고 다시 만든다. 그 위에 phase 스물,
receipt·intent 여럿, 재개 규칙, pinset별 v8 journal, 실행 레지스트리, Map storage permit이
쌓였다. 재조사해 보니 그 대부분은 두 질문에 답하려고 존재했다 — "리셋 도중 죽으면 어디서
재개하는가"와 "이 DB가 이번 회차에 만든 그 DB인가". 그 기계가 낸 비용은 ADR-50 목록 그대로다
(영구 고착된 pinset, 봉인된 실패, 탈출구가 새 커밋뿐인 상태).

### 결정

1. **자동 리셋 경로를 없앤다.** 배포는 DB를 보존하고 멱등 one-shot으로 head까지 올린다
   (Map `alembic upgrade head` + 권한 재조정, Dagster storage one-shot, `pinvi-admin-bootstrap`).
   DB를 지우는 길은 `ktdctl pinvi-pair rebuild-pinned --restart --reason "<사유>" --confirm`
   하나다(rebuildable 모드에서만). 리셋 전 백업은 강제하지 않는다.
2. **영속 상태는 전역 `deploy-status.json` 하나다** — `absent` / `in_progress` / `committed`.
   pinset별 journal, phase, receipt, permit, 실행 증거는 없앤다. 재개는 없고 처음부터 다시 돈다
   (모든 단계가 멱등이다). committed와 같은 pair를 다시 돌리면 빌드 없이 수렴만 한다. 상태 파일이
   없거나 채택에 실패해도 결과는 전체 경로 한 번이지 리셋이 아니다.
3. **기계가 강제하는 성질은 다섯이다.** (1) 이미지는 핀된 커밋에서 빌드된다(라벨 + 해시 잠금
   의존성) (2) migration이 런타임보다 먼저 끝나고 Manager가 head를 독립으로 읽는다 (3) mutator는
   한 번에 하나(`/run/lock` flock 하나) (4) 무엇도 자동으로 리셋되지 않는다 (5) 비밀은 출력되지
   않고 Dagster gRPC는 loopback이다. 이 다섯을 두 번 증명하거나, 빌드 때 정해진 사실을 런타임에
   다시 확인하거나, root 소유 상태를 root로부터 지키는 검사는 걷어낸다.
4. **그대로 두는 것.** pinset id 공식(`canonical_pinset_sha256` 바이트 동일 — 바꾸면 committed
   세대를 못 찾는다), 2-revision 핀 원장, Map/PinVi 쌍 계약 preflight **게이트**(회전 전),
   M05 격리 하네스, 컨테이너별 이미지 대조(companion 포함), one-shot writer 퇴역.
5. **C6c 보호 참조는 리터럴 표 대신 파생 규칙으로 둔다.** UI/API 사용자는 git 리뷰 없이 compose
   env를 고친다 — in-model 행위자다. 그 후보의 (service, env key) → 보호 변수 참조는 설치된 릴리스
   git compose의 참조의 부분집합이어야 한다. 보호 변수는 민감 키 이름이거나 값이 `.env` 비밀과 같은
   변수다. runtime 서비스의 `env_file`은 계속 금지한다.
6. **락은 먼저 합치고 나서 줄인다.** rehearsal 모드에서 UI mutator는 다른 락 파일을 잡는다.
   backend API와 legacy override retirement까지 `/run/lock`의 전역 락 하나로 모은 뒤에야 pinned
   lease와 env 파생 락을 없앤다.
7. **호스트 스크립트는 같은 변경에서 함께 바꾼다.** chain16·repin.sh·gen_attest.py·run-d2.sh는
   v6/v8 파일에 묶여 있다. kor-travel-map의 `scripts/n150/`로 옮겨 버전 관리한다.

### 잃는 보장 (사용자 승인, 2026-09-26)

- **A. journal**: 중간 재개, phase별 증거, 크래시와 재개 사이의 `.env`/compose 변경 감지.
- **B. 실행 결박**: 막힌 pinset 28개·실행 27개의 영구 거부(경고로 바뀐다 — 알고 재배포할 수 있다),
  Manager 리비전과 pinset의 기계 결박(기록만 남는다).
- **C. Map storage 봉인**: DB oid·system identifier·이미지·config sha 결박, DB 안 append-only 기록,
  매 기동 정확 catalog 대조, entrypoint argv 봉인(loopback 가드만 남는다).
- **D. 설치기**(1,887줄 → 약 120줄): 설치 중 root 변조 감지(`.env` identity, RECORD digest,
  dev/ino), crash-reconcile 상태기계, 백엔드 재시작 지연 옵션. releases/와 symlink로 바꾸되
  compose 프로젝트 루트는 resolve하지 않는다(상대 bind가 지워질 release 경로에 묶이지 않게).
- **E. 소스 봉인**: 워크트리 불변화, symlink·submodule 금지, 로컬 origin 확인 — 실행마다
  `fetch` + `git archive <sha>`로 바꾼다. SHA가 곧 증명이다.
- **F. Map 측 attestation 체인**: 러너 스냅샷, `/etc` attestation, gen_attest.py.
- **G. 실패 출력**: 닫힌 어휘. 원문을 스크럽해 남긴다(#399가 1단계). `.env`에 없는 비밀은
  스크럽을 빠져나갈 수 있다.
- **H. Manager의 Map DB 권한 재검증**: virgin/bootstrap attestation. Map migration one-shot과
  런타임 head 확인에 맡긴다.
- **리셋을 기본에서 뺀 대가**: 배포가 빈 DB 경로를 증명하지 않는다(`--restart`·M05·CI에서만),
  손으로 만든 drift가 살아남는다, 낮은 head로 되돌릴 수 없다(roll-forward 또는 `--restart`),
  Map 서비스 login의 `.env` 비밀번호 회전이 배포로 반영되지 않는다(후속 reconcile),
  `pinvi-admin-bootstrap`이 매 배포 bootstrap admin을 복구한다, `--restart`가 유일한 파괴 경로다.

### 순서

doc-only ADR(이것과 Map ADR-102) → A(storage 영수증 없이 통과) → Map M1(storage one-shot 멱등화)
→ Map M2 + 호스트 스크립트 → B1(`deploy_status`·ensure helper, 미연결) → B2(전환, `--restart`,
현재 committed 세대 채택 — 추가 리셋 0회) → B3(v8·evidence 삭제) → C(락 통합) → D(permit mount
제거, v6 쓰기 중단). 결정 2와 무관한 항목(설치기·소스 봉인·실패 출력·compose 규칙)은 그 뒤 각자.
급한 Map 수정이 생기면 전환 전 구 모델로 리셋 포함 배포를 한 번 더 허용한다.

### NOTE: C 범위 — 하나의 락에 있는 것과 일부러 뺀 것 (2026-09-27, C-2)

락은 `/run/lock/kor-travel-docker-manager/global-mutation.lock`(G) 하나다. 모든 획득은
`LOCK_EX|LOCK_NB`이고 기다리지 않는다 — launcher·CLI는 종료 코드 2(또는 non-zero), backend
API는 409 `MANAGER_MUTATION_ACTIVE`. 예외는 비root 개발용 `local`의 `$HOME` 락 하나다.

**G 위에 있는 것** (production·rehearsal 공통):

- launcher: `run-pinned-rebuild-once`(재구축), `run-m05-isolated-e2e-once`(M05), trusted installer.
- `ktdctl pin` mutator(rotate·rotate-pair·apply-pending·rollback·block·init …), `rebuild-pinned`.
- `ktdctl compose-boundary` stage·retire·activate-concierge — C-2 전 rehearsal은 pinned lease
  P만 잡았다(2026-11-02 갱신: 1회성 stage·retire는 지웠고 activate-concierge만 남았다).
- backend API의 Manager 자기 프로젝트 컨테이너 조작·설정·초기화·compose 저장, frozen recovery —
  C-2 전 rehearsal은 실행 사용자 `$HOME` 락을 잡고 있었다(모드 검사에서 거절되긴 했지만 락은
  G와 무관했다).
- 관리자 비밀번호 변경의 `.env` 단일 키 재작성 — retire가 lock 아래에서 읽은 바이트로 `.env`를
  다시 쓰므로, 그 사이의 비밀번호 변경이 조용히 사라지는 lost update를 닫는다.

재구축의 세 번째 획득(`.env`에서 유도한 락)은 C-2부터 G와 같은 key라 재진입 no-op이다. 파일 락은
G와 P 두 개이고, P는 C-3에서 지운다.

**일부러 G 밖에 둔 것** — Manager의 compose·`.env`·레지스트리·`/opt` 상태를 바꾸지 않거나
제안에 그친다:

- **백업**: standalone backup·gc·rehearse-restore는 역할별 `.backup.lock`을 그대로 쓴다. cron
  (03:15·03:30·03:55 UTC)은 C의 영향을 받지 않는다. pinvi backup이나 rehearse-restore는 지금처럼
  `--restart`와 겹칠 수 있다.
- **offbox 동기화**.
- **제안**: runtime-pin 요청 POST/DELETE와 `ktdctl pin clear-pending`. `apply-pending`이 G 안에서
  다시 검사한다.
- **transport 컨테이너**: 외부 target `transport`, 정확히 compose 프로젝트
  `kor-travel-transport`에 등록된 컨테이너(`kor-travel-transport-backend-1`·`-frontend-1`)의
  SDK start·stop·restart. 남의 compose를 바꾸지 않고 Manager 락이 지키는 대상도 아니다.
  이름 접두사로 넓히지 않는다 — 같은 저장소의 별도 compose 프로젝트
  `kor-travel-transport-admin`은 Manager에 등록되지 않았고 이 범위에 없다. (2026-09-28 개정:
  처음 이 줄은 개명 전 이름의 접두사 glob으로 적혀 있었다 — target이 `airport`에서
  `transport`로 바뀌면서 정확한 프로젝트 이름으로 좁혔다.)

### NOTE: C 완료 — 락을 줄였다 (2026-09-27, C-3)

결정 6의 "줄인다"가 끝났다. Manager의 파일 락은 G 하나다.

- pinned lease P(`pinned-runtime-rebuild.lock`)와 그 획득 함수를 지웠다. 재구축은 G를 한 번
  잡고(launcher가 물려준 fd면 검증해 그대로 쓴다) 그 안에서 `.env`를 캡처·검증하고 본문을 돈다.
  세 번째 획득과 그 lock snapshot도 없다. 캡처 뒤 `.env`의 디스크 재확인은 하지 않는다 — 재구축
  본문은 캡처한 snapshot(동결된 Compose 문서와 그 effective 값)으로만 돌고, 본문 내내 쥔 G가
  Manager의 모든 `.env` 쓰기를 막는다(C-3 적대 리뷰: 대신 둔 대조가 같은 객체끼리 비교해 실패할 수
  없었으므로 지웠다).
- 경로 유도는 `manager_mutation_lock_path`: `local`만 `$HOME` 개발 락이고, 미지정·미지의 모드를
  포함한 나머지는 전부 G다(fail closed). `KTDM_C6C_DEPLOYMENT_LOCK` override를 지웠다. 경로는
  `.env` 파일 값으로 정하고 프로세스 환경으로 **채우지** 않는다(ADR-41의 교훈). 단 프로세스 환경의
  `KTDM_DEPLOYMENT_ENVIRONMENT`가 명시적으로 local이 아니면 파일이 local이어도 G다 — 프로세스
  환경은 락을 **더 엄격하게만** 바꾼다(파일만 고치고 재시작하지 않은 backend).
- root 요구는 재구축 입구의 root 검사와 G 디렉터리 소유자 검사가 그대로 맡는다.
- C 밖에 남긴 것(D 이후): CLI의 terminal block 상속 fd 예외와 M05 launcher의 fd 전달,
  installer의 자체 lock 코드, ADR-41의 획득 뒤 재검사 정리.

### NOTE: D-1 — v6 manifest의 reader를 옮기거나 지웠다 (2026-09-27, D-1)

순서의 마지막 항목 D(permit mount 제거, v6 쓰기 중단)를 세 PR로 나눈다 — D-1 reader 이전·삭제,
D-2 v6 쓰기와 v6 코드 삭제, D-3 permit mount 제거. 각 릴리스는 직전 릴리스 위에 설치되고, 직전
릴리스로 되돌려 설치해도 동작한다. D-1은 v6 쓰기를 건드리지 않는다 — 커밋은 계속 쓰지만 아무도
읽지 않는다.

- **M05 driver는 `deploy-status.json`을 읽는다.** `_source_pair_preflight`가 private v6 manifest 대신
  state root의 `deploy-status.json`을 읽고, 기록이 없거나 읽히지 않으면·`committed`가 아니면·pinset이
  현재 release와 다르면·`schema_heads.map_application`이 materialize된 Map source에서 파생한 head와
  다르면 실행권 소비 전에 `pair_contract_invalid`와 닫힌 어휘 진단 넷 중 하나로 거부한다. 읽기는
  `materialize_pinned_runtime_sources` 뒤에 둔다 — 그 호출이 state root의 소유자·`0700`을 검증하고
  `read_deploy_status`는 그것을 보지 않는다. `manager_revision`·image는 대조하지 않는다(Manager 설치는
  재배포 없이 revision을 바꾸고, M05는 자기 이미지를 빌드한다). committed 배포에서는 옛 v6 대조와 같은
  값을 본다 — 커밋이 두 파일에 같은 head를 쓴다.
- **`in_progress`를 거부한다.** `begin_deploy`가 committed 기록을 덮어쓰므로, 실패한 배포(같은 pair
  포함) 뒤에는 한 번 commit될 때까지 M05가 멈춘다. 의도된 fail-close다 — 옛 v6 대조는 마지막 커밋
  세대만 보므로 그 뒤 실패한 배포를 몰랐다.
- **지운 것, 대체 없음**: `GET /api/v1/pinned-runtime/generation`, root `ktdctl pin publish-generation`,
  `pin verify`의 `generation_public_copy`·`generation_pinset_binding` 키와 그 exit-1 분기, rebuild
  preflight §2(`GENERATION_UNVERIFIED`). `pin verify` 종료 코드는 pin registry·execution registry·회전
  intent·runtime-pins 공개 사본만으로 정한다. preflight의 `can_start`는 §1 때문에 이미 늘 false였으므로
  바뀌지 않는다.
- **잃은 것(기록된 손실)**: 공개 generation view. 비-root backend·UI·Map·PinVi는 배포가 어디까지
  끝났는지 볼 수 없고, root가 `deploy-status.json`·rebuild `result.json`을 읽는다. 다시 필요해지면 두
  번째 공개 사본이 아니라 ADR-41의 "소유자는 root, 접근만 그룹" 패턴으로 연다.
- **D-2까지 남긴 것**: 커밋의 v6 manifest·공개 사본 쓰기와 `pinned_runtime_generation.py`의 v6 함수(이제
  테스트만 부른다). D-1 아래로 되돌린 Manager의 M05 driver·`pin verify`가 v6를 읽으므로 쓰기는 D-1
  설치 뒤에 멈춘다(D-2). 순서를 뒤집으면 새 pair 배포 뒤 옛 M05가 "pinset differs"로 멈춘다.
- 교차 저장소: Map `docs/integration-map.md`와 PinVi `docs/runbooks/live-mutating-e2e.md`의 generation
  API 절차는 "`ktdctl pin verify` exit 0 + M05 launcher preflight 통과"로 바뀐다(문서 PR만, 코드 변경 없음).

### NOTE: D-2 — v6 쓰기를 멈추고 v6 코드를 지웠다 (2026-09-27, D-2)

D-1이 설치된 위에서 커밋의 v6 쓰기를 멈춘다. 커밋이 남기는 기록은 `deploy-status.json` 하나다.

- **커밋은 v6를 쓰지 않는다.** `compose_service`의 커밋은 `write_deploy_status`만 부른다. 그 기록
  쓰기가 실패해도 검증이 끝난 런타임을 내리지 않는다는 규칙은 그대로다 — 상태는 `in_progress`로
  남고 다음 실행이 처음부터 다시 돈다. 덤으로, 옛 `write_manifest` 안의 공개 사본 쓰기가 런타임이
  뜬 뒤 실패해 배포를 실패로 만들던 자리가 없어졌다.
- **지운 코드**: `pinned_runtime_generation.py`의 `PinnedRuntimeManifest`, manifest·generation·candidate
  evidence payload parser(살아 있는 호출자가 manifest reader뿐이었다), `read_manifest`·`write_manifest`,
  공개 사본 경로·발행·reader와 그 결박·요약 helper, private·public JSON IO helper, manifest 상수,
  `PinnedRuntimeStatePaths.manifest` 필드. 남긴 것은 in-memory `PinnedRuntimeGeneration`·
  `MapApplication300CandidateEvidence`·`generation_logical_sha256`(rebuild `result.json`의
  `generation_sha256`), 배포 mode 검증과 state 경로 함수다.
- **남긴 것**: `TRUSTED_PUBLIC_ROOT`와 `/var/lib/kor-travel-docker-manager-public` — runtime-pins·
  runtime-executions 공개 사본이 쓴다. `migrate-execution-v6`·`ExecutionIdentityV6`·
  `pinned-runtime-candidate-v6/` image prefix는 v6 manifest와 무관한 이름이라 그대로다.
  `KTDM_PINNED_RUNTIME_PUBLIC_ROOT`는 더 아무 의미가 없다(`.env`에 남아 있어도 무해).
- **on-disk 계약이 옮겨 갔다.** v6 스키마 동결은 끝났고, 이제 동결 대상은 rebuild와 M05가 함께 읽는
  `deploy-status.json`이다 — 옛 version reader 없이 `_VERSION`을 올리면 둘 다 멈춘다
  (`runtime-pin-registry.md` §1-2).
- **되돌림 하한**: 호스트의 v6 파일은 더는 갱신되지 않으므로 D-2 이후 되돌릴 수 있는 가장 낮은
  Manager는 D-1이다. D-1 이전 release의 M05 driver는 그 옛 파일을 현재 pinset과 대조하므로 D-2
  이후 새 pair가 커밋되면 "pinset differs"로 멈춘다.
- **호스트 잔여물**: private·공개 `pinned-runtime-generation-v6.json`과 공개 `pinned-runtime-rebuild-v8.json`은
  아무것도 읽지 않는다. 지우는 것은 선택이고 D-1 이전으로 되돌릴 일이 없다고 판단한 뒤에만 한다
  (`prod-deployment.md` §8.1). 교차 저장소 변경은 없다.

### NOTE: D-3 — permit mount를 걷어냈다, D 완료 (2026-09-27, D-3)

D-2가 설치된 위에서 Map Dagster storage permit의 마운트·env·allowlist를 걷어낸다. 전제는 n150에 핀된
Map이 M1(`51ee65d4c`, ADR-102)을 포함하는 것이다 — M1 이후 storage one-shot은 permit 디렉터리도
`KOR_TRAVEL_MAP_DAGSTER_STORAGE_PERMIT_IMAGE_ID`·`..._STORAGE_CONFIG_SHA256`도 읽지 않는다.

- **지운 것**: Manager compose의 Map 서비스 넷(`kor-travel-map-dagster`·`-dagster-code-server`·
  `-dagster-daemon`·`-dagster-storage-migrate`)의 `/run/kor-travel-map-dagster-storage-permit` bind와
  `..._STORAGE_PERMIT_IMAGE_ID`·`..._STORAGE_CONFIG_SHA256`·`..._APPLICATION_FINAL_PERMIT_DAGSTER_IMAGE_ID` env,
  `kor-travel-map-api`의 죽은 `..._APPLICATION_FINAL_PERMIT_API_IMAGE_ID`. `config/docker-targets.yml`의 같은
  네 서비스 `compose_binds` 항목은 키째 지웠다(목록이 비면 validator가 거부한다). 코드에서는
  `compose_service`의 pinset별 영수증·permit 디렉터리 준비와 prebuild snapshot의 permit override,
  `MapApplication300ArtifactDirectories`, `generation_compose_environment`·`CandidateRuntimeBuild`의
  permit·config sha env, M05의 죽은 `KOR_TRAVEL_MAP_APPLICATION_FINAL_PERMIT_VOLUME`. compose가
  `${KOR_TRAVEL_MAP_DAGSTER_STORAGE_PERMIT_DIR:?}`를 쓰던 동안에는 셋 중 하나만 바뀌어도 모든 재구축이
  막히므로 compose·allowlist·코드를 한 PR로 옮겼다. Map 서비스의 compose bind와 `compose_binds`가 양방향으로
  같은지는 이제 계약 테스트가 본다.
- **남긴 것**: `KOR_TRAVEL_MAP_POSTGRES_IMAGE_ID`. M05의 `KOR_TRAVEL_MAP_DAGSTER_STORAGE_PERMIT_VOLUME` —
  M05는 Map 자신의 compose를 돌리고 핀된 Map revision이 아직 그 volume을 선언한다. Map이 standalone permit
  volume을 지운 revision이 n150에 핀된 뒤에 지운다. `MapApplication300CandidateEvidence.dagster_config_sha256`은
  판정에 쓰는 곳이 없고, `source_status`의 `_PERMIT_DIR`·`_FENCE_DIR` suffix는 이제 어떤 compose 변수에도
  걸리지 않는다(선택 D-4 — 앞의 것을 지우면 `result.json`의 `generation_sha256` 값이 바뀐다).
- **첫 수렴**은 `kor-travel-map-api`(env)·`-dagster`·`-dagster-daemon`·`-dagster-code-server`를 다시
  만든다. storage one-shot은 전체 경로에서만 돈다. `.env`에 남은 `KOR_TRAVEL_MAP_DAGSTER_STORAGE_PERMIT_DIR`·
  `..._CONFIG_SHA256`은 무해하다(`prod-deployment.md`의 퇴역 키 목록).
- **D 완료 — 잃은 것(기록된 손실)**:
  - 공개 generation view(D-1). 비-root backend·UI·Map·PinVi는 배포 진행을 볼 수 없다.
  - M05는 실패한 배포(같은 pair 포함) 뒤 한 번 commit될 때까지 거부한다(D-1).
  - M1 이전 Map pinset(예: Map `6511441f` / pinset `e4909e26`)으로 되돌리면 storage one-shot에서 실패한다 —
    그 이미지는 permit을 요구하는데 마운트가 없다(`dagster_storage_permit_unavailable`). 배포는
    `in_progress`로 남고 runtime은 멈춘 채다. 복구는 roll-forward(M1 이후 pair로 회전해 재구축)뿐이고,
    가드를 다시 넣지 않는다.
- **되돌림 하한**: Manager는 여전히 D-1이다. D-2·D-1 release는 permit 디렉터리를 스스로 만들어 마운트하고
  M1 이후 Map은 그것을 무시하므로, D-3 아래로 되돌려 설치해도 동작한다.
- **D 밖에 남긴 것**: C-3 NOTE의 CLI terminal block 상속 fd 예외와 M05 launcher fd 전달, installer 자체
  lock 코드, 위의 M05 volume과 선택 D-4. 호스트의 `<state_root>/map-application-300-artifacts/`·
  `map-application-300-candidate/`는 아무것도 읽지도 쓰지도 않는다 — 지우는 것은 선택이다
  (`prod-deployment.md` §8.1).
- 교차 저장소: Map `docs/architecture/dagster-boundary.md`의 "Manager가 전환기 동안 permit 디렉터리를 계속
  마운트한다"는 서술이 더는 사실이 아니다 — Map 문서 PR만 필요하다(코드 변경 없음).

### NOTE: D(설치기) I-1 — 설치 root symlink의 소비자를 먼저 옮겼다 (2026-09-27, I-1)

잃는 보장 D(설치기)를 세 단계로 나눈다 — I-1 소비자 이전, 한 번뿐인 수동 레이아웃 전환, I-2 새
설치기. D-1/D-2와 같은 순서다: 읽는 쪽을 먼저 옮기고 쓰는 쪽을 나중에 바꾼다. I-1은 옛 설치기로
평평한 레이아웃에 설치되고, 거기서는 resolve와 lexical 경로가 같으므로 동작이 바뀌지 않는다.

- **레이아웃 해석.** ADR의 "releases/와 symlink"는 `/opt/kor-travel-docker-manager` → 상대 symlink
  `ktdm-release-<sha40>`, 실제 release는 `/opt/ktdm-release-<sha40>/`(root 0755)로 둔다. `/opt/.../releases/<sha>`
  + `current`는 기각했다 — 안정 경로가 바뀌어 launcher 넷·systemd·Map 호스트 스크립트를 한 번에 고쳐야
  하고 상대 bind 서비스가 한 번 재생성된다. release를 `/opt` 바로 아래에 두므로 resolve한 `..`와 lexical
  `..`가 같은 `/opt`를 가리키고(형제 저장소 기본값 `../kor-travel-concierge` 등), `ktdm-release-`는
  `kor-travel-docker-manager`와 문자열 접두가 겹치지 않는다. compose v5.2와 venv가 symlink 경로를 그대로
  쓰는 것은 n150에서 실측했다(`--project-directory <link>` → bind source `<link>/cfg`, `sys.prefix` 유지).
- **resolve하지 않는 자리**(compose 프로젝트 루트가 되는 경로): 재구축 root(`trusted_pinned_runtime_project_root`),
  환경 snapshot의 compose·override 경로(frozen `config`의 `--project-directory`가 된다), canonical `up`의
  `--project-directory`, legacy override retirement(2026-11-02부터 `concierge_activation`)의 project context(Compose cwd·`--file`·projection 임시 파일).
  하나라도 풀리면 상대 bind source가 `/opt/ktdm-release-<sha>`로 굳어 설치마다 컨테이너가 재생성되고 GC 뒤
  재시작에서 깨진다. 비교하는 쪽은 양쪽을 다 푼다 — 재구축 경로 가드, operator bind의 backend 소스 가드
  (한쪽만 풀던 것이라 symlink root에서 조용히 fail-open했다), candidate volume graph(원래 양쪽 다 풀었다).
- **symlink를 따라가는 자리**: 재구축 root·legacy retirement의 디렉터리 검사, 관리자 비밀번호 `.env`의 부모
  검사, M05 driver·`run-pinned-rebuild-once`·`trusted_manager_source_revision`의 설치 root 검사. 옛 코드는
  `lstat`로 symlink root를 거부했다. 따라간 대상이 디렉터리·root 소유·group/other 쓰기 금지인지는 그대로 본다.
- **provenance는 `.ktdm-source-revision` 하나다.** `trusted_manager_source_revision`(rebind-execution),
  `run-pinned-rebuild-once`, M05 driver, `source_status`가 release manifest를 읽지 않는다. 옛 설치기는 I-2까지
  manifest를 계속 쓰지만 아무도 읽지 않는다. `source_status`의 `inconsistent` 상태와 `manifest` 필드가
  없어졌다(UI는 쓰지 않았다).
- **잃은 것**: 설치 root의 lstat 신원 확인(dev/ino·symlink 거부)과 revision·manifest 두 기록의 교차 대조 —
  결정 3의 "root 소유 상태를 root로부터 지키는 검사"다. bind 가드의 resolve는 손실이 아니라 fail-open 수정이다.
- **되돌림 하한**: I-1 이하 어디로든 옛 설치기로 되돌릴 수 있다(평평한 레이아웃). 레이아웃 전환 뒤에는 옛
  설치기가 "canonical .env path" 검사로 해 없이 거부하므로, 그 아래로 가려면 전환을 먼저 되돌린다
  (`prod-deployment.md`에 I-2와 함께 적는다).

### NOTE: D(설치기) I-2 — 설치기를 release 디렉터리와 symlink로 다시 썼다, D 완료 (2026-09-27, I-2)

I-1과 한 번뿐인 레이아웃 전환(`prod-deployment.md` §3.0) 뒤에 설치기를 다시 썼다. 1,887줄이 196줄(주석·빈
줄 제외 145줄)이 됐다.

- **하는 일**: root 소유 clone인지 보고 `cd /` → G를 잡는다 → clone에 그 commit이 있는지 본다 → `/opt/ktdm-release-<sha>`에 revision 표식이
  없으면 `git archive <sha>`를 풀고 `chmod -R go-w`, 오프라인 wheelhouse로 venv, `ktdctl` wrapper(설치 root
  경로 shebang + `KOR_TRAVEL_DOCKER_MANAGER_PROJECT_ROOT`), import 확인, 마지막에 표식 → 지금 `.env`를 복사 →
  tmpfiles·backend·frontend 유닛·logrotate를 그 release에서 설치 → backend stop → symlink flip → `reset-failed`(깨진 release가 재기동 한도를 넘겼어도 롤백 start가 거절되지
  않게) → start → **그 유닛의 MainPID가 12901을 듣고** `/health` 200을 내는지 60초 → 직전 release 하나만 남기고 GC. flip 전
  실패는 설치 root와 도는 backend를 건드리지 않는다(`/etc`의 유닛은 이미 새 release의 것일 수 있다).
- **롤백은 옛 sha 재설치다.** 표식이 있는 release는 빌드 없이 재사용하고 지금 `.env`를 앞으로 복사한다. 손으로
  symlink를 넘기면 옛 `.env` 사본(옛 비밀·관리자 해시)이 살아나므로 문서로 금지한다. `.env`를 공유 symlink로
  두지 않은 이유는 관리자 비밀번호 재작성(`O_NOFOLLOW`), legacy retirement(`nlink 1`·`0600`), 재구축의
  `ENV_FILE == root/.env`가 모두 실제 파일을 요구하기 때문이다.
- **지운 것(D의 잃는 보장)**:
  - `.env` identity: 스냅샷·fd 재실행·단계별 대조·fd 복사. 모든 `.env` 쓰기가 G 아래에 있으므로(C-2) G 아래의
    `cp -p` 하나로 대체했다.
  - RECORD digest: `ktdctl` RECORD 행 갱신과 설치 감사·release manifest(`.ktdm-release-manifest.json`). 읽는
    쪽은 I-1에서 이미 옮겼다.
  - dev/ino: wheelhouse 스냅샷, lock fd 재검증(ADR-41 결정 2의 설치기 적용분), 앱 트리 신원·신원 기반 삭제.
  - crash-reconcile 상태기계(`trusted-release-transaction.json`, stage/rollback 디렉터리, trap). 표식을 마지막에
    쓰고 같은 sha를 다시 돌리는 것이 복구다.
  - 백엔드 재시작 지연 옵션. 항상 stop → flip → start다. `--restart-backend`·`--allow-live`는 호환을 위해
    받되 무시하고, `--env-file`은 없앴다.
- **D 목록에 이름은 없지만 함께 지운 것**: `/proc` 실행 중 프로세스 스캔(실행 중인 트리를 옮기거나 지우지
  않는다), lock 전 tmpfiles 자가 복구(`install -d`로 대체), 설치기가 방금 만든 트리에 대한 root 대 root 검사와
  `systemd-analyze verify` 필터, lease 디렉터리 감사(결정 3), 0755 `chmod` 목록과 `bindings.md` B-1(git index가
  유일한 정본이 됐다), clean checkout 검사(`archive <sha>`라 결과와 무관), 설치본 안의 `.wheelhouse` 산출물 —
  그래서 `provision-ktdm-offline-wheelhouse.py`의 `--source-wheelhouse`는 이제 필수다.
- **새로 요구하는 것(적대 리뷰)**: source clone이 root 소유여야 한다. 옛 문서는 hash 대조로 root staging한
  installer만 실행하라고 했지만 실제 운영은 운영자 clone에서 바로 돌렸고, 그 계정(공개 트래픽을 받는
  `ktdm-frontend`의 실행 계정과 같다)이 다음 설치를 가져갈 수 있었다. root clone이면 git도 root로 돈다(옛
  `sudo -u <clone owner>`가 없어졌다). 성공 판정은 포트를 차지한 남의 프로세스를 새 release로 오인하지 않게
  MainPID의 listener를 본다.
- **남긴 것**: G(`umask 077`로 만들고 `0:600:1` 확인, 일반 파일이 아니면 열기 전에 거부, 경합이면 종료 코드 2), state·request 디렉터리(request
  소유권은 처음에만 정한다), 정확한 sha, 오프라인 wheelhouse(root 소유·group/other 쓰기 금지 한 줄), `ktdctl`
  wrapper, tmpfiles(ADR-41 결정 1)·systemd·logrotate와 그 `.env` 값 검증(비root 계정, 안전한 절대 경로).
- **바뀐 운영 성질**: G를 설치 내내(빌드 포함 1~2분) 쥔다 — 그동안 재구축·M05·UI mutation이 거절되고, 반대도
  같다. 설치는 항상 backend를 재기동하므로 G 밖에서 도는 UI 백업 job이 끊길 수 있다(옛 `--restart-backend`와
  같다). `backend/logs/`는 release 안에 있어 GC 때 사라진다(journald가 정본). 설치 root 밖에 남는 옛 설치기
  산출물(`/var/lib/kor-travel-docker-manager/trusted-release-tools-*`·`trusted-tool-bootstrap*`)은 아무것도
  읽지 않는다.
- **되돌림 하한**: I-1이다. 새 installer로 I-1을 설치하면 표식이 있는 레이아웃 전환 release를 재사용한다. 그
  아래는 §3.0 역전환 뒤 옛 installer로 간다. C-3 NOTE가 남겨 둔 "installer 자체 lock 코드"는 이것으로 끝났다.

### NOTE: E(소스 봉인) E-1 — 소스 reader를 파일 읽기로 옮겼다 (2026-09-27, E-1)

잃는 보장 E(소스 봉인)를 세 단계로 나눈다 — E-1 reader 이전, E-2 M05의 실행별 checkout, E-3 재구축 소스를
`fetch` + `git archive <sha>`로. D·I와 같은 순서다: 읽는 쪽을 먼저 옮긴다. E-1은 호스트 상태를 바꾸지 않는다.

- **재구축의 Map 계약 reader**(`candidate_contract` 단계 — 수렴 포함 매 실행): `docker-compose.yml`과 추적
  env_file을 `git show`·`ls-tree`·`cat-file` 대신 materialize된 source root에서 파일로 읽는다. root는 핀된
  revision 그대로의 트리이므로 같은 바이트다. env_file 규칙은 그대로다(일반 파일·실행 비트 없음 = 옛 "100644
  blob", 64 KiB, UTF-8, 보호 이름 금지, 없으면 건너뜀). 정화되지 않은 환경에서 root git을 부르던
  `_run_git_read`·`_run_git_bytes`가 없어졌다.
- **M05 `_pair`**: 네 표면 파일도 source root에서 읽는다. PinVi attestation이 service 표면을 그 표면의 릴리스
  revision에서 읽으므로 그 object를 보충하는 fetch는 E-2까지 남는다.
- **드러난 것**: 이 reader를 부르는 테스트는 함수 전체를 대역으로 바꾸고 있어서, source가 git 저장소가 아니면
  모든 재구축이 깨지는데도 CI는 초록이었을 것이다. 이제 `.git` 없는 디렉터리를 실제로 읽힌다.
- **잃은 것**: 없다. git index의 "추적되는 100644 blob"이 파일의 "일반 파일·실행 비트 없음"이 됐고, 트리가
  핀된 revision인 한 둘은 같다.

### NOTE: E(소스 봉인) E-2 — M05가 봉인 트리를 떠났다 (2026-09-27, E-2)

M05 본문은 봉인된 source 트리 대신 **실행별 checkout** 둘(`<leaf>/runtime/map-src`·`pinvi-src`)에서 돈다.
`checkout_pinned_run_source`가 `git init` → canonical HTTPS에서 핀된 revision만 `fetch --depth 1` →
`checkout --detach`로 만든다(재구축과 같은 정화된 root git). SHA가 곧 증명이라 tree·clean 재확인은 없다.

- **archive가 아니라 checkout인 이유**: PinVi attestation(`m05_activation_attestation.py`)이 진짜 clean
  checkout(`--show-toplevel`·HEAD·`status --porcelain --untracked-files=all`)과 Map의 service 릴리스 revision blob을
  요구한다. Map checkout이 그 revision을 함께 받는다. 이 예외를 없애려면 PinVi PR과 재핀이 필요하다.
- **preflight 자신은 fetch하지 않는다.** `_pair`의 fetch 보충(봉인 Map 트리의 object store에 service 릴리스
  revision을 넣던 것)이 없어졌다 — 그 object는 본문의 checkout이 받는다. 재사용하는 source materialize는 그
  pinset의 봉인 트리가 아직 없을 때(예: 회전 직후 재구축 전)만 받는다 — E-3 전까지 그대로다.
- **순서**: checkout은 `runtime_setup_workspace`(claim 전)에서 만든다. fetch가 실패해도 실행권을 쓰지 않는다.
  compose·빌드·러너·attestation이 모두 같은 두 checkout을 쓴다. cleanup이 지우고, 지우지 못하면 receipt의
  `disposable_run_worktree_retained`(이름은 그대로, 뜻은 "실행별 checkout이 남았다")만 켠다.
- **지운 것(E의 "워크트리 불변화" 중 M05 몫)**: 일회용 worktree 재유도(`expected_tree` 교차 대조, submodule·commit
  확인 포함)·제거·
  잔여물 요약 증거(`disposable-run-worktree.json`), 봉인 사후조건(실행이 봉인 트리를 건드리지 않았다는 관측).
  봉인 트리는 M05 본문에 쓰이지 않으므로 지킬 것이 없다.
- **남은 것**: 재구축 source의 봉인·staging(E-3에서 archive로), rotation preflight(결정 4의 게이트).

### NOTE: E(소스 봉인) E-3 — 재구축 소스를 fetch + archive로 바꿨다, E 완료 (2026-09-27, E-3)

재구축(과 M05 preflight)의 source는 revision으로 이름 붙은 디렉터리다 —
`<state_root>/pinned-runtime-sources/<role>-<revision>/{tree/, source.json}`. 없을 때만 임시 bare에 canonical
HTTPS에서 그 revision을 `fetch --depth 1`로 받아 `git archive`(`tar.umask=0022`, 저장소의 export-ignore·
export-subst는 `info/attributes`로 끔)를 풀고 `source.json`(role·revision·tree)을 쓴 뒤 rename으로 놓는다. 있으면
git을 부르지 않는다. `pinned_runtime_sources.py`는 754줄에서 401줄이 됐다(M05 실행별 checkout 포함).

- **"실행마다 fetch"의 해석**: 디렉터리 이름이 SHA이고 그 SHA가 곧 증명이므로 "없을 때만 fetch하고 같은
  revision은 재사용"으로 읽었다(설치기 I-2와 같은 방식). 같은 pair의 수렴은 네트워크 없이 끝나고, 새 pair의
  첫 재구축만 GitHub가 필요하다(전과 같다). revision 단위라 한쪽만 바뀐 회전은 다른 쪽을 다시 받지 않는다.
- **GC**: 재구축이 G 안에서 materialize 직후 이번 pair가 쓰지 않는 `<role>-<revision>`과 끊긴 `.partial-*`를
  지운다(실패해도 배포는 계속, 기록부터 지운다). M05와 preflight는 지우지 않는다.
- **손상**: 이름을 붙이기 전에 `os.sync()`로 내용을 디스크에 둔다 — 이름 붙은 트리는 git 없이 재사용되기
  때문이다. 기록이 없거나 깨졌거나 다른 revision을 가리키면(전원 차단, 끊긴 GC) 거부하지 않고 지운 뒤 다시
  만든다 — SHA로 이름 붙은 캐시라 다시 만드는 것이 언제나 안전하고, 거부하면 수동 삭제 전까지 모든 재구축과
  M05 preflight가 막힌다(적대 리뷰).
- **파일 모드**: 0444/0555 봉인이 0644/0755(실행 비트는 git index 그대로, 디렉터리는 호출자의 umask와 무관하게
  0755)가 됐다. 이미지 안의 파일 모드가 바뀌므로 새 pinset의 이미지 digest가 달라진다. 기존 pinset은 태그된
  이미지를 재사용하므로 다시 빌드하지 않는다.
- **지운 것(E 전부)**: 워크트리 불변화(0555/0444 봉인과 재사용 때마다의 전수 walk), symlink 금지 walk,
  submodule 금지(archive에서 gitlink는 빈 디렉터리가 되므로 빌드가 크게 실패한다), 로컬 origin 확인(`.env`의
  `*_REPO_DIR` checkout을 source 소유자 권한으로 읽던 동의 증거와 privilege drop), 결정 3에 따른 부수 제거(clean
  검사, 하위 디렉터리 owner/0700/symlink 재검사, staging·promotion 상태기계, 호출자 state_paths 대조).
  `.env`의 두 checkout은 재구축·M05의 입력이 아니다(readiness 화면과 비핀 compose 기본값만 쓴다).
- **남긴 것**: 정화된 root git(hook·credential·file/ext 프로토콜 없음, HOME·global/system config 없음, HTTPS만) —
  비-root 사용자의 gitconfig가 `insteadOf`로 URL을 바꿔 root로 코드를 돌리지 못하게 하는 유일한 장치다. DTO
  필드(role·root·revision·tree)는 그대로라 `candidate_git_tree`와 `generation_sha256`은 바뀌지 않는다. M05 본문의
  실행별 checkout(E-2 — PinVi attestation 때문에 archive가 아니다).
- **되돌림 하한**: 조건부로 I-1 그대로다. `<state_root>/pinned-runtime-sources-v5/`와 `.env`의 두 checkout을 그대로
  두면 옛 release는 봉인 트리를 오프라인으로 재검증하고, 없으면 네트워크로 다시 만든다. 새 레이아웃은 옛
  release가 읽지 않으므로 무해하다. v5 디렉터리 삭제는 선택이다(`prod-deployment.md` §8.1).

### NOTE: 잃는 보장 G(실패 출력) G-1 — 스크러버 하나와 출력 경계 (2026-09-27, G-1)

이 NOTE의 "G"는 잃는 보장 G(실패 출력)다 — C NOTE의 전역 락 G와 다르다. G를 세 PR로 나눈다 — G-1 스크러버와
출력 경계, G-2 재구축 경로의 봉인 해체(원문 tail), G-3 M05 채널 하나. 새 원문을 열기 전에 오늘의 누출부터 막는다.

- **스크러버 하나**: `services/secret_scrub.py`. 규칙은 민감한 key 이름의 값(길이 4 이상, `SERVICE_KEY` 추가, SQL
  `''` 변형 포함), 값 안의 URL userinfo 비밀번호, 호출자가 넘기는 추가 값(M05 생성 비밀 — G-3)이다. 원천은 프로세스
  환경과 `.env`다. `.env`가 없으면 프로세스 환경만 가리고, 있는데 읽지 못하면 원문 대신 그 사실만 낸다. 문자열만이
  아니라 dict·list 구조를 모양째 가린다. inspect 응답·UI compose 검증(`docker_service`)과 프런트엔드 사전 검증 목록
  (`configValidation.ts`, 일치를 테스트가 본다)도 같은 조각 목록을 쓴다 — `*_SERVICE_KEY`는 이제 inspect에서 가려지고
  UI에서 리터럴 값 저장이 거부된다(`${VAR:-}` 보간은 그대로 통과).
- **출력 경계**: CLI stderr(재구축 실패 원문, 모든 명령의 마지막 catch-all, targets config 한 줄, compose 명령 결과와
  `action` 결과 전체), API 오류 본문(계약 오류 세 핸들러 — post-mutation의 `restoration` 포함, ensure 500, 컨테이너
  config·reset·action 500), M05 driver(G-3). 원인 문구는 그대로 보이고 비밀만 가린다.
- **오늘 막은 누출**: 재구축 CLI의 `ValueError` 원문, 명령 처리기가 잡지 않은 예외의 Python 기본 traceback, targets
  config 분기의 `OSError` 원문(그 분기가 `OSError`를 잡으므로 처리기의 아무 `OSError`나 가리지 않은 채 찍혔다),
  post-mutation `restoration`과 컨테이너 설정 실패 본문의 compose 출력. 재구축 경로는 JSON 판정도 남긴다. 그 밖의
  잡지 않은 예외는 가린 traceback과 종료 코드 1이다(Python 기본값과 같다).
- **지운 것**: 쓰이지 않던 `_redact_c6c_output`·`redact_config` 경로.
- **남는 누출 부류(기록)**: 규칙에 걸리지 않는 비밀 — `.env`·환경에 없는 값, 목록에 걸리지 않는 key 이름, 변형된
  형태(JSON escape, percent-encoding, base64, compose `$$`), 4자 미만 값. #399부터 같았다.

### NOTE: 잃는 보장 G(실패 출력) G-2 — 재구축 경로의 봉인을 해체하고 원문 tail을 싣는다 (2026-09-27, G-2)

재구축 실패는 이제 원래 예외 그대로 올라가고, 출력 경계(G-1 스크러버)가 한 번 가린다.

- **봉인 해체**: `PinnedRuntimePrejournalFailure`(고정 문구 "candidate preparation failed"), 16개 단계 집합의 검증,
  journal watermark와 두 표식(`prejournal`/`journal reached`), 빌드 fan-out의 서비스 표식을 지웠다. 단계 이름은
  `_rebuild_stage(stage)`가 예외에 속성으로만 붙인다(가장 안쪽 단계가 이긴다, 타입·메시지·traceback 불변) —
  `rebuild_failure_stage(exc)`가 읽는다. 이제 `DeploymentContractError`만이 아니라 OSError 같은 예외도 단계를 얻는다.
- **typed 진단 추출 삭제**: Map Dagster storage migration error JSON의 코드, PinVi admin bootstrap
  `{error_code, phase}` 허용 목록, Compose attach prefix 판독, 중복 key 거부 파서, `allow_typed_error_diagnostic`.
  같은 정보가 원문 tail에 그대로 들어 있다.
- **원문 tail**: `services/errors.py`의 `command_output_tail` 하나(스트림당 끝 16 KiB, 자른 첫 줄은 버린다 — 비밀의
  뒷조각만 남으면 스크러버가 알아보지 못한다). Compose 명령 실패는 `pinned runtime rebuild Compose <args> failed
  (exit N)`에 stderr를, one-shot `run`이면 stdout도 붙인다(다른 명령의 stdout은 데이터라 싣지 않는다). `compose
  config`는 stderr만 — stdout은 비밀이 보간된 설정 문서 자체다. 같은 helper를 buildx(DEVNULL → capture), base
  image pull·inspect, 정적 head 명령, PinVi fence psql, `database_runtime._run_checked*`(stderr만), root git에
  붙였다. root git 실패는 첫 줄을 상수로 두고 명령(경로)을 그 아래에 둔다 — M05 preflight는 그 첫 줄만 낸다.
  호출자가 없던 `alembic heads` 검사는 지웠다.
- **CLI**: 실패 분기가 하나다. `--json`은 `{"status": "failed", "stage": …}`(단계 밖이면 `stage` 없음) —
  `classification`과 `service`는 사라졌다. 원인은 가린 traceback으로 stderr에 간다. `pin` 계열 실패 문구도
  같은 스크러버를 지난다(원문 tail을 실을 수 있다).
- **launcher**: `run-pinned-rebuild-once`의 claim 해제(`<pinset>.prejournal-NN` 개명, 시도 상한 5, `claim-released`
  마커)를 지웠다. claim은 감사 기록일 뿐이고 같은 pinset의 재실행은 다음 ordinal을 받는다. 옛 호스트의
  `.prejournal-NN` 파일은 ordinal 계산에 들어가지 않는 무해한 기록이다.
- **CLI가 예외 문구를 그대로 찍는 자리를 없앴다**(적대 리뷰): 계약 오류(`ComposeCandidateContractError`는
  `ValueError`)가 compose tail을 싣게 되자 `action`·`ensure`의 `print(str(exc))`가 가리지 않은 채 냈다. 모든 예외
  출력과 JSON `detail`이 한 helper(`_scrubbed_message`)를 지나고, 테스트가 원문 출력 자리의 부재를 본다.
  `--json`이 아니면 실패 단계를 한 줄로 낸다. `.env`를 읽지 못한 사용자에게는 root로 다시 돌리라고 말한다.
- **스크러버 원천**(적대 리뷰): 합치지 않고 key·값 쌍을 모은다 — 프로세스 환경, 보간한 `.env`, 보간하지 않은
  `.env` 원문. compose는 프로세스 환경을 앞세우고 재구축은 원문을 넘기므로, 합치면 실제로 쓰인 값이 빠졌다.
- **잃는 것**: result.json의 journal 전후 분류. 그 분류를 읽던 소비자는 이 launcher의 해제 판정 하나였다.
- **남는 누출 부류(기록)**: G-1과 같다. 여기에 더해 one-shot 컨테이너가 자격증명을 변형해(JSON escape 등) stdout에
  찍으면 tail에 남는다. 잘린 조각도 남는다 — psql은 긴 문장을 약 60열로 줄여 `LINE 1: ...`로 되풀이하고, 여러 줄
  값(PEM)은 tail 경계에서 잘릴 수 있다. 16 KiB를 넘는 한 줄은 싣지 않고 그 사실만 적는다. tail은 root 0600 `stderr.log`와 409 API 본문(G-1 경계에서 가림)으로만 나간다.

### NOTE: 잃는 보장 G(실패 출력) G-3 — M05는 항상 캡처하고 채널이 하나다, G 완료 (2026-09-27, G-3)

- **항상 캡처**: `KTDM_M05_FORENSIC_CAPTURE`·`--forensic-capture`/`--no-forensic-capture`·파일별 증거 leaf
  (`failed-*-command.json/.stderr/.stdout`, `*-exception.txt`, compose config 증거) 없음. `_command`는 모든 외부 명령의
  두 스트림을 받아 스트림마다 끝 256 KiB만 남긴다(ring, 잘린 첫 줄은 버린다). 호출자가 받는 stdout은 데이터라
  실패에 싣지 않는다(`compose config`는 크기와 넘침 사실만).
- **채널 하나**: 실패하면 진행 phase·phase·diagnostic·종료값·두 스트림 끝부분·traceback(`__context__` 포함)을 한 텍스트로
  모아 가린 뒤 stderr로 낸다. launcher는 그것을 output leaf의 root 0600 `stderr.log`(driver보다 먼저 만든다)로 받는다.
  잡지 않은 예외(모듈 로드 중 포함)는 가린 excepthook이 낸다. receipt(`result.json`)에는 여전히 phase만 실린다.
- **생성 비밀은 생성 시 등록**: `_random_secret`이 스스로 가림 대상에 오르고, `_write_env_file`이 자식에게 넘기는 env 파일의
  민감 값(파생 해시·compose `$$` 형태 포함)을 올린다. `_RAW_ENV_NAMES`·`_register_forensic_scrub_*` 목록은 열한 개를
  놓쳤다. 가림은 Manager의 스크러버 하나(`scrub_failure_text`)다.
- **닫힌 어휘 삭제**: `_SOURCE_DIAGNOSTIC_PREFIX`·`_PAIR_DIAGNOSTICS`·`_SAFE_DIAGNOSTICS`, fresh-init 진단 runner(Map
  오류 문구를 종료 코드로 바꾸던 entrypoint override)·`_MAP_FRESH_INIT_EXIT_DIAGNOSTICS`, receipt의
  `map_fresh_init_reason`과 launcher의 `DIAGNOSTIC_TOKEN`. Map fresh-init은 자기 entrypoint로 돌고 원문이 tail에 남는다.
  preflight·rotation preflight는 어떤 거부든 가린 첫 줄을 낸다. deploy-status를 읽지 못한 이유, rotation `git show`의
  stderr, HTTP status와 짧은 body도 diagnostic에 실린다(stderr.log에만 가고 receipt에는 가지 않는다).
- **launcher**: `pin verify`·`block-execution`의 stderr를 버리지 않는다. preflight stderr도 통과시킨다.
- **G 완료 — 가린 원문이 나가는 채널**: rebuild leaf와 M05 leaf의 `stderr.log`(root 0600), preflight·rotation preflight 한 줄,
  CLI stderr와 `--json` `detail`, API 오류 본문. 닫힌 채 남는 것: receipt·registry·result.json 스키마(phase 어휘와 key 집합은
  launcher 계약이다), consume-failure marker.
- **스크러버 규칙**: 민감한 key 이름의 값(4자 이상, SQL `''` 변형 포함), URL userinfo 비밀번호, 호출자 추가 값. 원천은 합치지
  않은 key·값 쌍 — 프로세스 환경, 보간한 `.env`, 보간하지 않은 `.env`, (M05) 생성 비밀과 env 파일 값.
- **남는 누출 부류**: 원천에 없는 값, 목록에 걸리지 않는 key 이름의 값, 변형(JSON escape·percent·base64), 잘린 조각(psql
  `LINE 1:` 60열 절단, tail 경계의 여러 줄 값), 4자 미만.
- **적대 리뷰 반영**:
  - fresh-init 진단 override가 없는 서비스에 얹혀 compose가 거부하던 것이 우연한 claim 전 검사였다. 그래서
    `--profile fresh-init config`에 그 서비스가 있는지 claim 전에 명시적으로 본다(`runtime_setup_map_config`).
  - `finally`의 cleanup·terminal block·소비 기록 실패도 실패 텍스트를 낸다. 통과한 본문을 소각하는 자리라서다.
  - 256 KiB를 넘는 한 줄은 그렇다고 적는다. `true`/`false`/숫자 env 값은 가림 대상이 아니다.
  - rotation preflight의 git 실패는 stderr 마지막 줄을 붙인다. 잘린 HTTP body는 토큰 조각을 버린다.
  - Ed25519 개인키 본문도 가림 대상이다. excepthook이 실패하면 원문 대신 고정 한 줄을 낸다.
- **남는 것(기록)**: 자식이 만든 비밀(PinVi `docker-app.sh`의 일회용 migrator 비밀번호, 로그인 세션 JWT)은 어느 원천에도
  없다. preflight 한 줄이 journald로 가므로 저엔트로피 `.env` 값은 `<redacted>` 자리로 드러날 수 있다(가림 오라클).
  driver는 `/opt/kor-travel-docker-manager/.env`만 본다 — 없으면 조용히 프로세스 환경으로만 가린다.
- **다음**: fresh-init 서비스 이름(`db-application-schema-fresh-300` → 핀된 Map의 `db-application-schema-fresh`)과 ADR-100/101
  role 변경은 M05 포팅 PR에서 한다. 그 전까지 핀된 Map으로는 M05가 claim 전에 `runtime_setup_map_config`로 멈춘다.

### NOTE: 결정 5 P-1 — C6c 보호 참조를 설치된 릴리스 compose에서 파생한다 (2026-09-27, D5 P-1)

- **원본**: 설치기가 설치할 때마다 git에서 `docker-compose.yml`을 읽어 release에 읽기 전용 사본 `.ktdm-release-compose.yml`(0444)로
  쓴다(추출 분기 밖 — 같은 revision을 다시 설치하면 빠진 사본이 복구된다). UI는 `docker-compose.yml`을 제자리에서 고치므로 그것은
  원본이 될 수 없다. release(마커가 있는 디렉터리)에 사본이 없으면 거부한다. 개발 checkout에서는 compose 파일 자체가 원본이다.
- **규칙**(`services/compose_references.py`): 자리(서비스 env key, 서비스의 다른 필드, 최상위 항목)마다 후보가 참조하는
  보호 변수는 원본이 같은 자리에서 참조하는 것의 부분집합이어야 한다. 보호 변수는 이름이 민감하거나(`is_sensitive_key`)
  값이 `.env` 비밀을 **담는** 변수다(DSN). `.env` 비밀은 민감한 이름의 값 중 4자 이상이고, 숫자·불리언이 아니며, 원본
  텍스트에 없는 값이다(원본 기본값 `admin`은 비밀이 아니다). secret·config mount는 그 항목의 `environment:` 변수를, 값 없는
  env key(`KEY:`, 목록의 `KEY`)는 같은 이름의 변수를(compose가 환경에서 끌어온다), `env_file`은 언제나 보호된 참조로 센다.
  비밀 값이 글자 그대로 들어 있어도 자리를 밝혀 거부한다.
- **P-1은 병행**이다. raw 검증기의 리터럴 표 검사가 먼저 자기 문구로 거부하고, 파생 규칙은 그 뒤에 돈다. 표가 놓친 것이
  여기서 잡힌다 — 공유 PostgreSQL 비밀(`KOR_TRAVEL_SHARED_POSTGRES_PASSWORD`)과 geo·concierge·weather·transport 비밀은
  어느 표에도 없어서 다른 서비스로 옮겨도 통과했다. P-2에서 표를 지우고 P-3에서 문서를 고친다.

### NOTE: 결정 5 P-2 — 리터럴 보호 참조 표를 지웠다 (2026-09-27, D5 P-2)

- **지운 것**: raw 검증기의 이름·값 스칼라 스캔과 그 허용 경로 표(`_DATABASE_ALLOWED_NON_ENV_PATHS`,
  `_PINVI_DATABASE_URL_ALLOWED_PATHS`), 값 표(`_CANDIDATE_PROTECTED_VALUE_ENV_NAMES`), 이름 합집합에만 쓰이던
  `_DATABASE_SECRET_ENV_NAMES`·`_CURATION_PRINCIPAL_ENV_NAMES`, 13개 서비스 `env_file` 금지 목록, Map·PinVi PostgreSQL
  password secret의 sole-consumer 스캔, secret·config `environment:` 이름 스캔과 그 하드코딩 면제 셋. resolved 검증기의
  스칼라 스캔·배선의 `.env` 재대조(`_CANDIDATE_ALLOWED_API_ENV_SOURCES`·`_CANDIDATE_SOURCE_DEFAULT_VALUES`)·`env_file`
  목록도 지웠다 — resolved 문서는 raw가 원본과 대조한 참조를 보간한 결과라 다시 증명하지 않는다(결정 3).
- **대신**: 파생 규칙이 옛 이름 스캔의 자리(bind·env_file 내용 검사보다 앞)에서 돈다. bind source·`env_file` 내용 스캔은
  남기되 `.env` 비밀 **값**만 찾는다(`secret_values_for`). 파일이 변수 이름을 적는 것은 누출이 아니다 — 스크립트는 자기가
  쓰는 env 이름을 적고, 컨테이너가 그 값을 받는지는 파생 참조 규칙이 본다. 옛 Map role bootstrap 면제
  (`_MAP_ROLE_BOOTSTRAP_SOURCE_TARGETS`)가 규칙이 됐다. 이름까지 찾게 두면 파생 이름 집합이 넓어져 운영 compose의
  `rustfs-init` bind 파일이 거부됐다(n150 미리보기에서 잡았다 — 배포 전부를 막았을 것이다).
- **남긴 것**: 값을 잠그는 것 — `_CANDIDATE_CANONICAL_API_ENV_VALUES`(raw 배선의 정확한 값), 필수 서비스 집합, UI의
  계약 잠금(`_CONTRACT_LOCKED_ENV_NAMES_BY_SERVICE`). 실행 중 재증명(결정 3 범위)과 Map 저장소 compose 검사
  (`_MAP_SOURCE_PROTECTED_ENV_VALUES`)는 이 결정 밖이다.
- **테스트**: 표 등록을 강제하던 테스트와 S4(family 게이트가 소비자 스캔을 건너뛸 수 있다) 가정 테스트 둘을 지웠다 —
  파생 규칙은 진입점의 무조건 호출 하나이고, 진입점 테스트가 그것을 결박한다. sole-consumer 테스트는 같은 문서를
  파생 규칙에 태운다.

### NOTE: G 위의 진입점 하나 추가 — `ktdctl dagster-plane converge` (2026-10-15)

재구축의 공용 Dagster plane 수렴 조각만 같은 G·같은 환경 계약(rehearsal/rebuildable)·같은 compose 호출(`up -d --no-deps
<plane>`)로 따로 도는 명령을 G 위 목록에 더한다. generation·pin·DB·`.env`를 바꾸지 않고 plane daemon·webserver만 다시
만든다 — Manager 설치가 공용 workspace를 바꿔 plane이 unhealthy인데 preflight가 재구축을 막는 경우의 출구다
(`docs/prod-deployment.md` §8.2).

## ADR-52: 공용 PostgreSQL instance는 PID 1에 init을 두고, healthcheck는 exec 형식으로 binary를 직접 부른다

- 상태: accepted
- 날짜: 2026-09-28
- 결정자: 사용자("PR + 즉시 배포" — init: true·exec healthcheck·stop_grace_period·shm_size 승인), Claude
- 관련: ADR-44·45(공용 instance), #426(Dagster 서비스에 같은 처방), `docs/shared-postgres-onboarding.md`

### 컨텍스트

`kor-travel-shared-postgres`가 2026-09-25 11:20, 09-25 21:00, 09-26 04:32, 09-27 08:32,
09-28 03:28(UTC)에 "server process (PID N) exited with exit code 2" → "terminating any other
active server processes" → crash recovery를 겪었다. recovery는 `recovery_init_sync_method=fsync`로
73GB PGDATA를 훑고 end-of-recovery checkpoint까지 가서 매번 3~11분 걸렸고, 그동안 concierge·PinVi·
weather·transport·geo 전 테넌트가 "database system is in recovery mode"를 받았다.

조사로 확인한 것(kor-travel-geo 세션의 읽기 전용 조사, 적대 검증 포함):

- 죽은 다섯 PID는 로그를 한 줄도 남기지 않았고 `DETAIL: Failed process was running`도 없다 —
  **backend가 아니다.** OOM·signal·PANIC·JIT·`/dev/shm` 오류도 그 시각에 없다.
- PG16 postmaster의 `CleanupBackend`(postmaster.c)는 거둔 자식이 0·1 외의 코드로 끝나면
  BackendList를 보기 **전에** `HandleChildCrash`를 부른다. postmaster가 컨테이너 PID 1이면
  (`HostConfig.Init` 없음) docker exec·healthcheck가 남긴 고아가 전부 그것의 자식이 된다.
- healthcheck가 `CMD-SHELL pg_isready ...`(timeout 5초)였다. 이미지의 dash는 명령을 exec하지
  않고 fork하고, `pg_isready`는 Debian의 Perl `pg_wrapper`를 거친다. 호스트 I/O stall(consumer
  SATA SSD 86% 사용, 에이전트 빌드가 겹친 시각)로 probe가 timeout되면 docker는 `sh`만 죽이고,
  고아가 된 `pg_isready`는 서버가 응답하지 않아 exit 2(`PQPING_NO_RESPONSE`)로 끝난다.
- 같은 기계(셸 래퍼 + 거두지 않는 PID 1)가 #426에서 Dagster 서비스에 좀비 565개를 쌓았다.
- 09-25 08:03의 unclean stop은 별개다 — `systemctl restart docker`가 docker 기본 10초 뒤
  postgres를 SIGKILL했다(`stop_grace_period` 없음).
- `shm_size`가 없어 `/dev/shm`이 docker 기본 64MB다. 옛 geo 전용 instance는 512mb였고, 09-22에
  "could not resize shared memory segment"가 한 번 있었다.

고아의 출처(healthcheck냐 사람·에이전트의 `docker exec sh -c psql`이냐)는 PID 수준으로 증명하지
못했다 — docker가 probe timeout kill을 debug 레벨에서만 남긴다. 그래서 두 출처를 **모두** 막는다.

### 결정

`kor-travel-shared-postgres`에:

1. `init: true` — PID 1은 docker-init이고, 어떤 경로로 생긴 고아든 그것이 거둔다. postmaster는 그
   종료 코드를 보지 않는다. image의 `STOPSIGNAL SIGINT`(fast shutdown)는 docker-init이 그대로 전달한다.
2. healthcheck를 exec 형식으로 바꾸고 binary의 절대 경로(`/usr/lib/postgresql/16/bin/pg_isready`)를
   부른다 — 중간 셸도 Perl wrapper도 없으므로 timeout 때 죽는 것은 probe 자신이다. `-t 3`을 명시하고
   docker `timeout`을 10초로 벌려 probe가 먼저 끝나게 한다.
3. `stop_grace_period: 300s` — fast shutdown의 checkpoint를 기다린다.
4. `shm_size: 512mb` — 병렬 질의의 dynamic shared memory 자리.

C6c 서버 형태 계약(`_POSTGRES_ALLOWED_SERVICE_KEYS`)에 `init`·`stop_grace_period`를 더하고, healthcheck
프로그램 검사가 exec 형식에서는 argv[1]만 프로그램 자리로 보게 고쳤다. 예전 검사는 argv 전체를
셸 payload로 읽어 `-h`·`127.0.0.1`을 "비정본 프로그램"으로 거부했다 — 그대로 두면 이 변경이 배포
전체를 막는다. 허용 프로그램 집합(`pg_isready`·`test`·`cat`)은 그대로고, exec 형식의 `sh`·`env`·`psql`도
여전히 거부된다.

### 근거

#426이 Dagster 12개 서비스에 같은 두 처방(exec 형식 + `init: true`)을 적용해 좀비 565 → 40을
실측했다. PostgreSQL에서는 고아가 좀비로 끝나지 않고 클러스터 전체 재시작이 된다는 점만 다르다.
map 전용 instance는 healthcheck가 `test "$(cat /proc/1/comm)" = postgres`로 **postmaster가 PID 1임을
전제**하므로 이 ADR의 범위 밖이다(그쪽은 kor-travel-map 소유의 compose 계약과 함께 바꿔야 한다).

### 결과

- `docker-compose.yml`: 위 네 가지.
- `c6c_deployment.py`: 허용 키 두 개, exec 형식 healthcheck 파서.
- 테스트: `test_shared_postgres_runtime_contract.py`(init·exec probe·`-t` < timeout·grace·shm 결박),
  `test_f1d_compose_contract.py`(exec 형식으로도 임의 프로그램 거부, 인자 있는 exec probe 통과,
  정본 공용 instance 형태 통과).
- 반영에는 컨테이너 재생성이 필요하다 — 모든 테넌트가 짧게(정상 종료 1~2분) 끊긴다. 에이전트 빌드가
  돌지 않는 시각에, 테넌트에 알리고 한다.

### 확인하지 않은 것

- 고아의 정확한 출처(healthcheck vs 수동 exec). 반영 전에 `docker events --filter
  container=kor-travel-shared-postgres --filter event=exec_die`를 걸어 두면 다음 사건의 출처가 남는다.
- 반영 뒤 일주일(에이전트 빌드가 포함된)에 exit-code-2 crash가 없는지.
- `recovery_init_sync_method=syncfs`(recovery 시간 단축)와 `shared_buffers` 재조정은 별개 결정으로 남겼다.

## ADR-53: Map의 두 DB를 공용 instance로 옮긴다 — ADR-35의 Map principal 경계를 이 topology에서 supersede

- 상태: accepted — 효력은 PR마다 다르다. 결정 4(튜닝·백업 예약분)는 MT와
  함께 생긴다. 결정 3의 울타리(R2·R3·R4)는 M1이 만들고, 결정 1·2·5와 결정 3이 공용 instance에 걸리는
  것은 M2(이동, `feat/map-db-shared-instance`)와 함께다 — M2가 코드·compose·문서를 그 모양으로 바꾸고,
  그것이 **사실이 되는 것은 창(runbook §4.4 B5)에서 M2를 설치하고 B9 adopt 재구축이 커밋할 때**다.
  설치 전이나 창에서 되돌려진 뒤에는 1~3·5가 n150에서 아직 사실이 아니다. ADR-35·ADR-37의 supersede
  표시는 M2가 달았다. M2를 설치한 뒤 B6 `.env` 편집 전까지는 Map DSN이 아직 퇴역 instance의 포트라
  C6c가 거부한다(`… (found 0)`) — Map/PinVi 재구축만이 아니라 Manager 프로젝트의 **모든** compose
  mutation(모든 테넌트의 대시보드 설정 변경·reset·없는 컨테이너 시작 포함)이 거부된다. 그래서 B6은 설치와
  같은 단계에서 바로 잇는다.
- 날짜: 2026-09-28
- 결정자: 사용자(오너 결정 C와 하위 결정 D1~D10), Claude
- supersedes: ADR-35 "Map principal 경계 원칙은 유지"(이 topology 한정), ADR-37의 Map 전용 instance 부분
- 관련: ADR-44~47, ADR-50, ADR-51, ADR-52(공용 instance의 init·exec probe·grace), Map ADR-103

### 결정
1. `kor_travel_map`·`kor_travel_map_dagster`는 `kor-travel-shared-postgres`에 산다. 전용
   `kor-travel-map-postgres`는 퇴역하고 PGDATA는 보존한다(롤백용).
2. Map fresh bootstrap은 **그 instance의 기존 admin**(`POSTGRES_USER`)으로, 그 admin secret을 **one-shot
   안에서만 실행 시점에** 읽어 돈다. 새 superuser·새 영속 DSN·Map env 키는 없다. Map 런타임은 받지 않는다.
3. 재구축은 공용 instance를 readiness로만 본다(up·recreate·restart 금지, R3). instance admin 소유 DB, 그리고
   소유자가 Map 두 DB 밖의 DB도 소유한 DB는 파기 대상이 아니다(R2). Dagster metadata role 비밀번호 회전은 그 role이
   아무것도 소유하지 않을 때만 한다. Map DB는 PUBLIC CONNECT를 닫고 앱 DB에 연결 상한 floor(0.4×usable)을 건다(R4).
4. 공용 instance를 Map의 튜닝(D4)으로 한 번 재기동한다: `pg_prewarm`(autoprewarm — 아래) +
   `pg_stat_statements`, `shared_buffers=1GB`, `work_mem=64MB`, `maintenance_work_mem=256MB`,
   `effective_cache_size=1536MB`, `random_page_cost=1.1`, `max_wal_size=2GB`, `shm_size: 1gb`, 현재 이미지 digest
   고정(이미지 교체 아님). `ALTER SYSTEM`은 쓰지 않는다 — 값은 compose `command:`가 정본이다.
   - autoprewarm은 **dump만** 모든 database를 덮는다(유효한 buffer 전부를 DB OID와 함께 적는다). reload는
     보장이 아니다: 파일을 DB OID 순으로 정렬해 database마다 worker 하나를 차례로 띄우고, free buffer가
     바닥나면 다음 worker를 띄우지 않으며 worker 안에서도 거기서 멈춘다(PostgreSQL `REL_16_STABLE`
     `autoprewarm.c`의 `apw_load_buffers`·`autoprewarm_database_main`). 1GB dump는 NBuffers에 가깝고, 그동안
     다시 붙는 테넌트가 free buffer를 쓴다. 그래서 OID가 가장 큰 — 가장 나중에 만든 — DB가 마지막에 올라오고
     아예 못 올라올 수 있다. M2 뒤에는 그것이 prewarm을 요구한 Map의 두 DB다. per-DB 단계는 두지 않는다
     (오너 결정 D4의 범위). 기동마다 `autoprewarm successfully prewarmed N of M` 줄이 실제 적재량이다.
   - 종료 checkpoint의 grace는 D4가 120초 이상을 요구한다. ADR-52의 `stop_grace_period: 300s`가 이미 그것을
     넘으므로 이 ADR은 값을 바꾸지 않는다. `init: true`와 exec probe도 ADR-52의 것이다.
   - Manager의 컨테이너 stop/restart가 그 grace(`Config.StopTimeout`)를 docker에 넘기는 것과, 대시보드의 한
     서비스 재생성(설정 변경·reset·없는 컨테이너 시작과 그 복구)이 `--no-deps`인 것은 이 ADR의 결정이 아니다 —
     compose 정의를 바꾸지 않아 이 결정의 창을 기다릴 이유가 없어 떼어 낸 #434의 것이다(n150에 `6af5dd1`로
     설치됨, `docs/docker-management.md` §7).
   - 백업의 디스크 예약분은 살아있는 `max_wal_size`에서 유도한다: max(2 GiB, `max_wal_size` + 1 GiB).
5. ADR-100 superset 창을 닫는다.

### 구현(M2)
- **instance는 DSN 포트에서 유도한다.** Map은 `KOR_TRAVEL_MAP_PG_DSN`(Dagster URL은 같은 authority),
  PinVi는 `pinvi-api`의 resolved `PINVI_DATABASE_URL`이다. 그 포트를 `-p`로 듣는 PostgreSQL 서버 서비스
  (declared ∪ witnessed, C6c 파서)가 **정확히 하나**여야 한다 — 이름·포트 리터럴이 없다
  (`database_runtime._instance_for_dsn`, C6c `_validate_map_database_dsn_instance`). Map DB 소유자는 그
  instance의 admin(`POSTGRES_USER`)이다(S1). 옛 "PinVi는 다른 컨테이너여야 한다" 검사는 지웠다.
- 재구축은 instance를 `compose ps`로만 본다(running·healthy·컨테이너 이름). `up`·이미지 대조·Map
  PostgreSQL secret 격리 검사와 후보의 `postgres_image_id`는 사라졌다. R3 울타리의 예외 집합(M1까지 Map
  전용 instance 하나)이 비어 **절대**가 됐다 — 재구축은 PostgreSQL 서버 서비스를 이름으로 부르지 않는다.
- **멈추기 전의 S1 판정**(`require_map_bootstrap_admin_ready`): bootstrap이 돌 때(앱 DB 없음·bootstrap
  전·`--restart`) admin이 superuser인지, database 0에 role 0·admin·`ktm_%`의 role setting이 없는지,
  `postgis`·`pg_prewarm`이 있는지, admin password(그 instance의 secret이 가리키는 변수)가 32–256자
  URI-unreserved이고 Map service·metadata password와 다른지, 그리고 그 password가 admin의 **살아있는**
  SCRAM-SHA-256 verifier에 맞는지(socket으로 `pg_authid`를 읽어 프로세스 안에서 비교 — 평상시 그 password로
  TCP 인증하는 것이 없어 회전·편집 drift는 창에서야 드러난다) 읽기만으로 본다. Map 스크립트가 여전히 정본이다.
  Dagster metadata DB가 없으면(`--restart` 제외) init이 거부할 metadata role도 같은 자리에서 거부한다
  (`require_map_dagster_metadata_initializable`) — 공용 instance에서는 다른 tenant의 role도 그 이름의 후보다.
- bootstrap one-shot은 `-e KOR_TRAVEL_MAP_POSTGRES_USER=<admin> -e KTDM_MAP_BOOTSTRAP_PGPORT=<port>`(runtime에서
  유도)를 받고, instance의 admin secret file을 `cat`해 DSN을 **셸 안에서** 만든다(T-SECRET 통과, §1.3(d)
  주 변형). C6c가 entrypoint·네 줄(`cat` 경로 = 자기 secret target, `exec` 경로 = 그 스크립트를 싣는 bind의
  컨테이너 경로)·secret 하나(Map DSN 포트 instance의 admin secret)·mount(`config/docker-targets.yml`의
  `compose_binds` 그 서비스 항목과 원소 단위로 같고 전부 `:ro`)·digest로 고정한 이미지·profile·restart·키 허용
  목록·env 키 허용 목록(계약표 행과 리터럴 스위치 둘)·실행 시점 키 부재를 고정한다. compose가 보간하는
  `$$`를 `docker compose config`도 `$$`로 내므로(n150 Compose v5.2.0 실측) raw·resolved가 같은 네 줄이다.
- R4(M1)는 공용 instance에서 두 가지를 더 한다: Dagster init이 `createdb` 직후 그 DB의 PUBLIC CONNECT를 닫고,
  R4 transaction의 끝(read-back 통과 뒤)에서 두 Map DB에 붙어 있지만 이제 CONNECT가 없는 client 세션을 끝낸다
  (REVOKE는 연결할 때만 검사된다).
- **admin secret 규칙은 이름이 아니라 모든 서버에서 유도한다**(`_assert_instance_admin_secret_holders`):
  서버의 `POSTGRES_PASSWORD_FILE` → `secrets[]` → 최상위 `secrets.<source>.environment`. 그 secret을
  마운트하거나 그 변수(resolved에서는 그 값)를 env에 드는 서비스는 instance 자신이거나, pinned runtime·그
  이미지가 아닌 `restart: "no"` one-shot이어야 한다. admin secret을 유도할 수 없는 서버는 거부한다.
  Map superuser secret을 이름으로 지키던 두 검사(소유자 배선·유일 소비자 스캔)를 대신한다.
- 백업 role `map_application`·`map_dagster`는 공용 컨테이너를 겨냥한다(포트·admin은 살아있는 컨테이너에서).
- Map DSN의 login은 이름으로 고정하지 않는다(M1과 같다) — C6c는 metadata user·instance admin 자리만 막고,
  그것이 Map의 login인지는 R4가 live role 그래프로 본다. D10으로 ADR-100 principal 이름 목록도 C6c에서 빠졌다.

### 받아들인 위험
- 공용 admin은 모든 tenant에 닿는 superuser다. Map의 pinned bootstrap 스크립트가 fresh bootstrap마다
  그 권한으로 돈다. 그동안 admin 비밀번호가 psql 인자로 호스트 프로세스 표에 보인다. n150의 `/proc`은
  `hidepid` 없이 붙어 있어 root만이 아니라 **호스트 PID namespace의 모든 프로세스**가 읽는다 — 권한 없는
  시스템 daemon(systemd-resolve·systemd-network·systemd-oom·_chrony·syslog·polkitd·messagebus·sshd privsep)도
  포함이다. 컨테이너는 자기 PID namespace라 못 보고, cAdvisor는 `comm`만 모은다. 호스트 후속: `/proc`을
  `hidepid=2`(모니터링용 gid 포함)로 붙이는 것과 Map의 `PGPASSFILE`.
- 공용 instance 장애가 Map 장애가 된다(2026-09-25~28 crash-restart 5회 — ADR-52가 원인으로 본 probe 고아를
  init·exec probe로 닫았고, 재기동 뒤 72시간 감시가 그것을 확인한다).
- **반대 방향도 결합이다.** Map의 가장 무거운 부하(PostGIS 3.5.2 on glibc, bulk load, 큰 jsonb 집계)가 모든
  테넌트가 공유하는 postmaster 안에서 돈다. Map backend 하나가 OOM으로 죽거나 segfault하면 postmaster가 **모든
  테넌트**를 crash-restart한다. 컨테이너 메모리 상한은 없다. 72시간 감시는 crash marker를 그것을 낸 database·
  질의로 귀속한다.
- 공용 instance를 `depends_on`하는 서비스가 20개에서 25개로 는다(Map의 API·Dagster webserver·code-server·
  storage-migrate·role bootstrap). 손으로 돌리는 `--no-deps` 없는 `up`/`run`이나 `create` 하나가 공용 서비스의
  정의가 drift된 동안 공용 instance를 재생성하는 길(아래 compose config hash 항목)이 그만큼 넓어진다. 2026-09-29 기준
  Map `scripts/n150`과 Manager 스크립트에는 그런 호출이 없다(grep).
- **앱 DB는 createdb부터 R4까지 PUBLIC CONNECT다.** Map fresh bootstrap이 `datacl IS NULL`을 요구하므로 먼저
  닫을 수 없다. bootstrap·alembic·Dagster init(몇 분) 동안 모든 tenant login이 붙을 수 있다. Map 데이터는 읽을
  수 없고(Map schema는 PUBLIC에서 걷힌다), R4가 CONNECT 없는 세션을 끝낸다. 남는 것은 bootstrap **전**에 붙은
  세션이 자기 이름으로 large object나 `ALTER DEFAULT PRIVILEGES`를 남겨 Map의 fresh 검사가 거부하는 경우다 —
  멈춘 뒤라 재구축이 실패하고 M-R 또는 수동 정리로 간다(fail-closed). Dagster DB는 createdb 직후 닫는다.
- **되돌림은 PinVi 아래에서 Map DB의 정체를 두 번째로 바꾼다.** B9가 커밋한 뒤 PinVi는 공용 instance의 새 Map
  DB를 상대로 돌며 그 DB의 cursor·ack·feature_id를 자기 `pinvi` DB에 남길 수 있다. M-R(V1–V9 실패 뒤 몇 시간)과
  인수 뒤 되돌림(몇 주 뒤)은 Map을 옛 12700 DB(이동 전 sequence·cursor)로 되돌린다. `--adopt-live-databases`는
  identity 게이트를 건너뛰므로 Manager의 어떤 것도 그 전환을 막지 않고, 거꾸로 간 Map cursor를 PinVi가 어떻게
  다룰지는 정해져 있지 않다. 그래서 두 되돌림은 0단계로 P5의 결합 상태 두 질의(Map 쪽은 그때의 live Map DB와
  옛 instance 둘 다, PinVi 쪽은 `pinvi`)를 돌리고, 한 행이라도 나오면 오너 결정(PinVi 계약대로 PinVi의 Map
  결합 상태를 리셋하거나, 되돌리지 않고 앞으로 고치기)으로 멈춘다(runbook §4.5).
- Map의 `ktm_*` role 이름·membership 그래프가 cluster 전역을 점유한다. `ALTER ROLE <admin> SET`·
  `ALTER ROLE ALL SET`이 생기면 다음 Map fresh bootstrap이 거부된다(재구축은 멈추기 전에 거부한다).
- `ktdctl pinvi-pair rebuild-pinned --restart`는 공용 instance에서 Map 두 DB와 PinVi DB를 지운다. launcher만
  그것을 넘기지 않는다.
- R2 울타리는 env 이름을 live 소유 관계로 좁힐 뿐, Manager가 기록한 DB identity에 결박하지 않는다(M1이 적고 M2가
  여기로 옮겼다, `docs/docker-management.md` §7.7): (1) 자기 이름의 DB **하나만** 소유한 다른 tenant login이
  metadata user·Dagster DB 이름으로 일관되게 박히면 배타성 검사를 지나고 `--restart`가 그 DB를 지운다 — 기록된
  identity가 없는 배포의 R4도 그 DB의 PUBLIC CONNECT를 걷는다. (2) PinVi drop 소유자에는 배타성을 걸지 않는다.
  2026-09-28 공용 instance에는 (1)의 모양인 login이 없다.
- Map DSN login은 이름으로 고정하지 않는다(M1과 같다). D10으로 C6c의 ADR-100 principal 이름 목록이 빠져, 그
  이름(예: `ktm_feature_runtime`)을 login으로 박은 `.env`는 C6c가 아니라 R4의 live 판정(멈추기 전 preflight, 앱 DB가
  이미 있을 때)과 Map bootstrap의 preflight(앱 DB가 없을 때 — 멈춘 뒤)가 거부한다.
- Map ops/audit 행과 Dagster 이력, 그리고 비-ops 행 일부(`feature_state_transitions` 25 등)와 설정성 행
  (`curated_*`·`provider_sync`, loader가 다시 쓸 때까지)을 잃는다(감사 dump·옛 PGDATA 보존).
  `pinvi`·`template_postgis`의 PUBLIC CONNECT는 남는다(후속).
- 튜닝은 cluster 전역이다: 64MB `work_mem`의 무거운 꼬리는 page cache를 밀어내고 swap에 닿을 수 있다(실측
  부하에서는 수용 가능, 72시간 감시 항목). dockerd 자체가 멈출 때는 systemd `TimeoutStopSec`(n150 90초)가
  300초 grace보다 먼저 끝난다(호스트 후속).
- 이 결정의 compose 변경을 설치하는 순간 공용 서비스의 compose config hash가 실행 중 컨테이너와 달라진다.
  그 사이에 공용 instance를 `depends_on`하는 **어떤** 서비스(db-init one-shot 포함)든 `--no-deps` 없는
  `up`·`run`(`run --rm` 포함)이나 `create`(그 플래그가 없다)가 하나라도 돌면 compose가 공용 instance를
  재생성한다(n150 Compose v5.2.0 실측). Manager의 한 서비스 재생성은 #434 뒤로 `--no-deps`라 의존 서비스를
  거쳐서는 이 길이 아니다. 그러나 `--no-deps`는 **공용 서비스 자신**을 재생성하는 것은 막지 않는다 — 공용
  컨테이너(`kor-travel-shared-postgresql`)의 대시보드·CLI 설정 변경과 reset은 그것을 설치된 새 정의로 다시
  만든다. 창의 게이트(Q-RUNS·HH:25–40·`CHECKPOINT`·로그 보존) 밖에서 모든 테넌트가 계획에 없이 재기동된다.
  사람·에이전트의 명령과 db-init 재실행(onboarding §7.3이 자가치유로 권하는 것)도 코드가 막지 못한다. 그래서
  설치 직후 계획된 재기동까지 한 창에서 가고, 창의 공지가 drift guard가 MATCH를 찍을 때까지 그것들 — 공용
  컨테이너 자신의 설정 변경·reset 포함 — 을 동결한다(되돌림 T-R에서 옛 정의를 설치한 뒤에도 같다). 재생성이
  아닌 stop/restart(`control_container`)는 동결하지 않는다.
- **지금 도는 #433 상태 대비** 이 튜닝은 dynamic shared memory(DSM)의 여유를 **줄인다 — 없애지 않는다.**
  병렬 hash 한 노드의 DSM 상한은 `work_mem × hash_mem_multiplier(2) × (max_parallel_workers_per_gather(2) + 1)`로
  96MB에서 384MB로 네 배가 되고, `/dev/shm`은 512mb에서 1gb로 두 배다. 동시에 최대로 자란 병렬 hash를 담는
  여유는 약 5.3개에서 약 2.7개로 절반이 된다. 여러 병렬 hash 노드를 가진 질의 하나가 1GB 가까이 쓸 수 있다.
  모자라면 마지막으로 할당한 질의 하나가 ENOSPC(`posix_fallocate`) 오류로 끝난다 — crash는 아니다.
  autoprewarm leader는 `max_worker_processes`(8, 기본값 실측) 한 칸을 상주로 쓴다. 그래서 병렬 worker로 쓸
  칸은 7에서 6이 된다. #433 재생성 뒤 약 18시간(512mb·16MB) DSM 오류는 0건이었다(2026-09-29 리뷰 실측, 그
  전 64MB·16MB에서는 18건). **72시간 감시에서 새 DSM 오류는 hard alarm이다.** 미리 합의한 후속은
  `shm_size: 2gb`다. 오늘의 비율을 되찾고, tmpfs라 segment가 있는 동안만 RAM을 쓴다. 공지한 창에서
  재생성한다. D4 자체는 다시 열지 않는다.
- `max_wal_size=2GB`는 두 비용을 키운다. 2026-09-29 리뷰 실측으로 #433 재생성 뒤 checkpoint 225번 중 57번이
  1GB의 WAL로 시작됐고, 최근 timed checkpoint 거리는 450–525MB였다. (1) WAL이 많은 부하에서는 crash
  recovery의 replay가 약 두 배까지 길어질 수 있다. 공용 instance의 09-25~28 crash-restart 다섯 번은 각각
  1–7분이었다. (2) 종료 때 내려야 할 dirty set의 상한이 128MB에서 1GB로 커진다. 그런데 dockerd의
  `TimeoutStopSec`는 90초 그대로다. 그래서 daemon이 거는 정지(재부팅·패키지 재시작)가 공용 instance를
  SIGKILL하고 crash recovery로 이어질 가능성이 커진다. docker.service `TimeoutStopSec=300` drop-in(호스트
  후속, 오너 결정)은 이 튜닝 **뒤가 아니라 함께** 하기를 권한다.

## ADR-54: 공용 Dagster 제어 평면 3단계 — 공용 daemon·webserver·gateway와 target별 합류 스위치

- 상태: accepted — 효력은 정의까지다. 모든 target이 `own`이라 plane은 빈 workspace로 돌고 어느 프로젝트도
  합류하지 않았다. 합류는 프로젝트마다 별도 PR·창이다(platform-topology.md §7 전환 runbook).
- 날짜: 2026-09-30
- 결정자: 사용자(D2 — gateway `11001`·webserver `127.0.0.1:11002`·daemon 포트 없음, D3 전역 12, D4 코드 선언,
  D6 관측 — 2026-09-30 개정, transport는 나중에 필드 하나와 파생 항목 하나로 합류), Claude
- 관련: platform-topology.md §7(2~4단계, G3-a·G3-b), ADR-20(단일 compose 파일 경계), ADR-50(과결박 없이),
  ADR-52(init·exec probe), 2단계(#443: `dagster_shared`·호스트 이미지·공용 `dagster.yaml`)

### 컨텍스트

2단계가 `dagster_shared`와 그 schema, Manager 소유 호스트 이미지(`kor-travel-dagster-host:<내용 해시>`),
공용 `dagster.yaml`(location별 상한은 `dagster/code_location`)을 세웠다. 아무것도 그것을 쓰지 않았다. 네
프로젝트(Map·PinVi·geo·weather)는 각자 webserver·daemon·메타DB를 쓰고, 소비자(API·UI)는 그 webserver를 부른다.
공용 plane으로 옮기려면 (1) 공용 daemon·webserver와 인증된 입구가 있어야 하고, (2) 공용 workspace가 합류한
code-server를 가리켜야 하며, (3) 프로젝트 하나를 옮길 때 code-server·소비자·옛 webserver/daemon이 함께
바뀌어야 한다 — 한 곳이라도 빠지면 두 daemon이 같은 schedule을 쏘거나 소비자가 옛 instance를 본다.

### 결정

1. **호스트 서비스.** `kor-travel-dagster-daemon`·`kor-travel-dagster-webserver`는 storage migrate와 같은 호스트
   이미지(tag·build context 동일), 비-root(`USER dagster`, uid 10001, `/opt/dagster/state` 쓰기 가능),
   `init: true`, `restart: unless-stopped`, migrate에 `service_completed_successfully`로 기댄다. env는 공용 URL
   앵커와 `DAGSTER_HOME`(daemon은 `DAGSTER_DAEMON_HEARTBEAT_TOLERANCE=300`)뿐 — run은 code-server의 자식이라
   앱 비밀이 필요 없다. daemon은 PinVi와 같은 storage 가드(비-Postgres instance면 기동 거부) 뒤 `dagster-daemon
   run`, healthcheck는 exec 형식 `dagster-daemon liveness-check`. webserver는 `127.0.0.1:11002`에서만 듣는다.
2. **모든 location을 보는 probe.** 프로젝트별 webserver의 `repositoriesOrError`는 location 하나만 떠도 초록이라
   여러 테넌트의 webserver에서는 한 테넌트의 실패를 가린다. 공용 webserver probe는 붙은 workspace 파일에서
   기대 location을 읽고 `workspaceOrError.locationEntries[*].locationOrLoadError.__typename`이 전부
   `RepositoryLocation`일 때만 초록이다. exec 형식, dagster를 import하지 않고(yaml·urllib), 자체 timeout(8초)이
   healthcheck timeout(10초)보다 짧고, gRPC를 부르지 않는다(webserver가 이미 가진 location 상태를 읽는다).
3. **gateway(`11001`).** weather·transport gateway의 형태 — nginx Basic Auth, same-origin이 아닌 브라우저 POST
   403(Origin 없는 POST는 아래 개정), `/health`만 무인증 204, `frame-ancestors 'self'`+iframe을 여는 프로젝트 UI(기본
   `KTDM_PROD_URL_GEO`, `KOR_TRAVEL_DAGSTER_FRAME_ANCESTORS`로 덮는다). 공식 nginx를 digest로 고정하고
   uid 101로 돌린다. 그래서 nginx 설정 전체를 Manager가 소유한다(`config/dagster-shared/gateway.conf`, pid·temp를
   `/tmp/nginx`로). 기동 스크립트는 fail-closed다 — 비밀번호가 비었거나(값이 비면 compose는 secret 파일을
   만들지 않는다, n150 Compose v5.2.0 실측), 사용자 이름·origin 값이 설정을 깰 모양이면 nginx를 띄우지 않는다.
   비밀번호는 secret 파일로 받고(`docker inspect`에 없다) htpasswd는 컨테이너 `/tmp`의 `{PLAIN}` 한 줄이다(원문이
   이미 그 컨테이너의 secret 파일에 있어 컨테이너 안 해시는 더 지키는 것이 없다). 비밀번호 env는 `:?`로
   요구하지 않는다 — 그러면 그 줄이 없는 `.env`에서 모든 compose 명령이 죽는다. Dagster webserver 자신의 CSP는
   지우지 않고 frame-ancestors를 두 번째 정책으로 더한다(브라우저는 둘 다 적용한다).
4. **합류 스위치와 파생 workspace.** target마다 `dagster: {control_plane: own|shared, consumers: {서비스: {env:
   internal|public[/경로]}}}`(registry가 형태를 fail-close로 검증한다). `config/dagster-shared/workspace.yaml`(2026-10-15 #481부터 호스트별 `workspace.<host>.yaml`, 옛 별칭은 2026-10-17 NH-4로 제거)은
   `shared` target의 code-server command에서 **파생**한다 — host `127.0.0.1`, port는 `-p`의 compose 기본값,
   `location_name`은 `--location-name`이 있으면 그것, 없으면 `-m`(상한 값과 같은 이름). 소비자 env만 선언인 이유:
   PinVi·geo API는 앱 코드의 기본값(`localhost:12802`, `127.0.0.1:12502`)에 기대어 compose에 그 env가 없어,
   compose만으로는 찾을 수 없다. 나머지(code-server, 옛 webserver·daemon, 그것에 기대는 gateway, 공용
   webserver·gateway, 공개 host env)는 모양에서 찾는다.
5. **렌더러를 두지 않는다 — compose가 렌더된 모양이고 테스트가 스위치에서 파생한 기대와 대조한다.** compose는
   단일 정본 파일이고(ADR-20: override·`include`·`COMPOSE_FILE` 거부) 주석이 계약의 일부다. 오버레이는 그 경계를
   깨고, 파일을 기계로 다시 쓰면 주석을 잃는다(주석 보존 YAML 라이브러리도 없다). 전환은 네 번뿐이고 각각
   검토되는 PR이다. 그래서 전환 PR이 compose를 손으로 바꾸고 `test_dagster_shared_workspace_is_derived.py`가
   빠진 단계를 이름으로 말한다: (a) code-server가 앵커와 공용 `dagster.yaml` 마운트를 받고(그 자리의 옛 마운트
   없이) gRPC가 `127.0.0.1`, (b) 선언한 소비자 env가 공용 webserver·공개 host로 풀리고 어떤 활성 서비스의
   env·build arg도 옛 webserver·gateway 포트를 부르지 않는다, (c) 옛 webserver·daemon·gateway가 `profiles:
   [legacy-dagster]`이고 어느 target의 `services`·`runtime_services`에도 없으며(`containers`에는 남아 되돌리기에
   쓴다) 활성 서비스가 그것에 기대지 않는다, 그리고 합류한 target이 있으면 plane target이 `all`에 있다. `own`
   target은 그 어느 것도 갖지 않는다. 같은 파일의 참조 구현 `_flip`이 모델 위에서 그 편집을 하고, 네 target
   모두에서 계약·workspace 파생·G3-b가 초록임을 보인다.
6. **빈 plane.** 모든 target이 `own`이면 workspace는 `load_from: []`이고 daemon·webserver는 healthy다(daemon은
   heartbeat만, probe는 기대 location 0개). plane target은 첫 합류 전까지 `all`에서 빠진다 — 그 전의 plane은 할
   일이 없고, 비밀번호 전에는 gateway가 기동을 거부하기 때문이다. 첫 합류 PR이 `all`에 넣는다(테스트가 요구한다).
7. **게이트.** G3-a — 첫 전환 전에 role `kor_travel_dagster_shared_app`의 연결 수를 전역 run 상한 12가 찬
   상태에서 잰다(`CONNECTION LIMIT`, dagster-postgres는 NullPool). 모자라면 db-init 두 문장과 테스트 기대를
   함께 올린다(2026-11-25부터는 ADR-68 — root `.env` 키를 바꾸고 db-init을 다시 돌린다). **2026-10-01 Map 전환 전 30 → 45**: weather·PinVi·geo 세 테넌트 1초 표본 745개(15분) 최대 6(평균 2.1),
   같은 시각 Map 전용 instance의 role 최대 5 — Map 합류 뒤 추정 약 11; 전역 run 12가 찬 최악(run worker마다 연결 하나
   이상 + daemon·webserver 스레드)은 30에 다가간다. 공용 instance `max_connections` 100에 지금 최대 43이 붙으므로 여유는
   약 57 — 45는 그 안이다. 창 스크립트가 Map forward의 펜스 전에 db-init을 다시 돌려(멱등 ALTER) live role에 적용하고
   `rolconnlimit`을 확인한다. D3(전역 12, Map 10)는 바꾸지 않았다(굶주림 증거 없음). G3-b — workspace location마다 `dagster/code_location` 상한이 있고 `shared` target의 location은
   모두 workspace에 있다(테스트).
8. **전환과 되돌리기**는 platform-topology.md §7 runbook이다 — drain, fence(옛 daemon 뒤 webserver 정지,
   `fence_ts`), switch(스위치를 바꾼 release 설치 → `ensure dagster` → `ensure P`), verify(probe·instigator
   동등·옛 DB tick 0·슬롯당 tick 하나·첫 run SUCCESS·전환 판정 SQL·소비자 격리). **D6 개정(2026-09-30, "관찰 기간을
   대폭 줄이고 모두 마이그레이션 후 함께 관측")**: 전환 사이에 soak이 없다 — 네 프로젝트를 잇달아 옮기고,
   넷이 모두 오른 뒤 약 24시간(일일 주기 하나, Map C7 prod gate GREEN 포함)을 함께 관측한 다음 4단계로 간다.
   옛 메타DB `DROP` 전 30일은 그대로다. 되돌리기는
   **공용 workspace에서 P를 먼저 내리고(`ensure dagster`) 옛 daemon을 띄운다(`ensure P`)** — 반대면 두 daemon이 쏜다.

9. **적대 리뷰(2026-09-30)로 더한 것.**
   - **내용 digest(H1).** bind source가 설치본 symlink(`/opt/kor-travel-docker-manager` → release)를 거친 경로라
     compose config hash는 경로 문자열만 본다. 전환·되돌리기로 workspace 내용만 바뀌면 daemon·webserver가
     재생성되지 않아 옛 workspace를 계속 읽는다 — 전진 전환은 P의 schedule을 조용히 멈추고(probe도 같은 옛 파일을
     읽어 초록), 되돌리기는 이중 발화한다. 그래서 공용 설정 파일을 붙인 상시 서비스는 그 파일 sha256 앞 16자를 env로
     싣는다: daemon·webserver는 `KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST`·`KOR_TRAVEL_DAGSTER_INSTANCE_DIGEST`, gateway는
     `DAGSTER_GATEWAY_CONF_DIGEST`, 합류한 code-server는 `KOR_TRAVEL_DAGSTER_INSTANCE_DIGEST`. 파생 테스트가 내용과
     대조한다. `ensure dagster --recreate`는 답이 아니다(target에 공용 PostgreSQL이 있다).
   - **gateway의 `/graphql`(H2·M1).** dagster-webserver는 Accept에 text/html이 없는 GET의 `query` 인자도
     실행한다(mutation 포함) — 교차 사이트 `<img>`가 캐시된 Basic Auth로 부를 수 있다. POST가 아닌 `/graphql`은
     **인자를 하나도** 받지 않고(`query`만 막으면 `?%71uery=…`·`?query=&query=…`가 지나간다 — nginx는 디코드 전 이름의
     첫 값을, Starlette는 디코드한 이름의 마지막 값을 본다, 재리뷰 MED-1), 브라우저의 `Sec-Fetch-Site`가 `same-origin`·`none`(또는 헤더 없음 — 비-브라우저)일 때만 받는다.
     `Upgrade` 요청(GraphQL subscription WebSocket — 모든 테넌트의 run·compute log)도 허용 Origin이 아니면 403이다.
     POST의 인자는 막지 않는다 — UI의 Apollo HTTP link가 모든 요청에 `?op=<OperationName>`을 붙이고
     (`createOperationQueryStringApolloLink`, 1.13.24 번들 확인; 처음 판은 인자 전부를 막아 UI를 깨뜨렸다, 재리뷰
     HIGH-1), POST는 이미 Origin·`Sec-Fetch-Site`로 갈리고 본문이 요청을 정한다. UI의 subscription WebSocket은 인자
     없는 `<origin>/graphql`이라 통과한다. UI HTML(`/`)은 iframe으로 열리므로 이 검사 밖이다. `limit_req`는 두지 않았다 — HAProxy 뒤에서는 모든 요청이 한
     주소로 오므로 Basic Auth 시도만이 아니라 UI 전체를 함께 조인다.
   - **daemon probe(M4).** workspace의 code-server 전부가 gRPC `SERVING`인지 본 뒤 **같은 프로세스를 exec**해
     `dagster-daemon liveness-check`로 넘어간다(두 번째 프로세스·셸 없음). daemon은 매 반복 workspace를 다시 읽으므로
     떠 있는 code-server는 로드된다. daemon 자신의 location 로드 상태는 노출되지 않으므로 runbook의 tick 검증(슬롯당
     하나)이 그 효과를 본다.
   - **버전 상한(M5, 계획 0.6).** webserver probe가 각 location의 `dagsterLibraryVersions`를 호스트 이미지에 설치된 같은
     배포판(`importlib.metadata`, dagster import 없음)과 비교해 더 높거나 모르면 빨갛다. runbook 4번이 그것에 걸린다.
   - **pinned 재구축(M2, 재리뷰 MED-2).** pinned 재구축(`RUNTIME_SERVICES`·`COMPOSE_BUILT_RUNTIME_SERVICES`), C6c 보호
     집합, 명시적 `compose_up("<서비스>")`, M05 하네스·이미지 보존, `legacy_override_retirement`가 옛 webserver·daemon을
     literal로 든다. frozen render는 `--profile bootstrap`만 켜므로 옛 서비스가 `legacy-dagster`로 가면 재구축에서
     사라지고, 명시적 `up <서비스>`는 꺼진 profile도 띄워 옛 daemon이 되살아난다. 그 참조를 스위치에서 파생하는 것은
     pinned 재구축·M05·C6c 계약 전체에 닿는 변경이라 이 PR에 넣지 않았다. 대신 계약 테스트가 옮기는 target의 옛
     서비스 이름(compose에서 파생)을 `backend/src`·`scripts` 전체에서 온전한 토큰으로 찾고, 하나라도 있으면 그 target의
     `shared`를 `(pinned)`로 막는다 — 목록 몇 개가 아니라 코드 전체라, 부분 파생이 게이트를 초록으로 만들지 못한다.
     2026-09-30 기준 Map·PinVi·geo(`legacy_override_retirement._GEO_SERVICES`)가 걸리고 weather만 열려 있다.
     **해제(같은 날, 후속 PR):** 그 참조는 전부 `services/runtime_topology.py`가 렌더된 모델(설치된 release의 reference
     compose·targets)과 스위치에서 파생한다 — `shared`면 옛 서비스는 어떤 실행 집합에도 없고 carrier인 code-server가
     slot을 잇는다. 모두 `own`이면 이름·집합·tag·호출 순서가 글자까지 같다. 게이트는 되돌아옴을 막는 문으로 남는다.
     (2026-11-02 갱신: `legacy_override_retirement`의 1회성 stage/retire와 `_GEO_SERVICES`는 지웠고, 남은 Concierge
     재생성 경로는 `services/concierge_activation.py`다.)
   - **포트는 literal.** `shared` code-server의 `-p`는 literal이어야 한다 — workspace는 정적 파일이라 `.env`의 포트
     override를 모른다. 계약 테스트가 요구하고 참조 전환이 literal로 바꾼다.
   - **옛 공개 host(b).** 활성 서비스가 옮긴 target의 옛 공개 host env(그 target 옛 서비스 컨테이너의 `prod_url_env`,
     예: `KTDM_PROD_URL_MAP_DAGSTER`)를 더 부르지 않는다.
   - **재리뷰 LOW.** 두 probe는 붙인 `workspace.yaml`·`dagster.yaml`의 sha256을 자기 digest env와 비교해, 호스트에서
     파일만 고쳐 컨테이너가 옛 내용을 들고 있으면 빨갛다(재생성하라는 뜻). 파생 테스트는 `config/dagster-shared/`의
     파일을 모르는 모양(디렉터리·절대 경로·긴 형식)으로 붙이면 건너뛰지 않고 빨갛다. 버전 상한은 location마다
     `dagster` 자신이 보고·비교됐어야 초록이다(보고하지 않거나 호스트 dagster 버전을 모르면 빨강).
   - **webserver도 storage 가드.** daemon과 같은 가드(YAML anchor 하나)를 지나 argv로 넘어간다(`sh -ec <가드> sh <argv>`).
   - **개정(2026-10-01, Map 전환 준비): 비-브라우저 API POST.** `Origin`과 `Sec-Fetch-Site`가 **둘 다 없는** POST는
     Basic Auth만으로 통과한다. 브라우저는 POST에 항상 Origin을 싣고(fetch·XHR·form), Fetch Metadata도 싣는다 — 둘 다
     없으면 브라우저가 아니므로 캐시된 자격증명을 빌려 쓰는 CSRF가 아니다. 그런 호출자는 스스로 Basic Auth를 실어야
     하고(없거나 틀리면 401), 교차 사이트·`null` Origin이나 Origin 없이 `Sec-Fetch-Site`만 실은 POST는 여전히 403이다.
     이유: C7 게이트의 queue sensor 조작은 bridge network의 Playwright 컨테이너에서 돌아 loopback webserver에 닿지
     못하고, 공개 host(이 gateway)로 GraphQL mutation을 보낸다. 서버 쪽 소비자(Map·PinVi·geo API)는 계속 loopback에
     붙는다. 격리 plane 통합 테스트가 no-Origin+인증 200, 인증 없음·틀린 비밀번호 401, 교차·`null` Origin 403,
     `Sec-Fetch-Site`만 있는 no-Origin 403을 본다.
   - **개정(같은 날): plane을 아는 pinned 재구축.** smoke가 공용 webserver에 자기 location을 묻는다(PinVi
     `/admin/etl/summary`, Map `/v1/ops/pipeline/*`). 그래서 Map·PinVi 중 `shared`인 target이 있으면 재구축이 PinVi
     smoke **전에** 그 carrier(code-server)를 띄우고 plane이 그 location을 싣게 한다(적대 리뷰 H1·M1·M3·L4 반영).
     - plane 서비스는 **frozen render에서** 모양(공용 workspace를 붙인 활성 `dagster-webserver`·`dagster-daemon`)으로
       파생하고, 설치된 release의 것과 다르면 거부한다. 붙인 workspace 파일에서 실을 location을 읽는다.
     - **한 규칙의 이중 발화 가드(M1).** 그 workspace의 location마다 그 location을 싣는 target(설치된 모델에서 파생,
       모든 Dagster target)의 plane 밖 webserver·daemon·gateway가 돌면 거부한다 — Map·PinVi만이 아니라 설치됐지만
       아직 펜스 전인 다른 target(앞으로의 transport)도. 어느 target도 싣지 않는 location이 있으면 거부한다.
     - **다시 만들 때만 `up -d --no-deps`(M3).** 떠 있는 daemon·webserver가 frozen render가 만들 컨테이너와 같으면
       `up`하지 않는다 — 이미지(render의 `image:` 참조의 image ID = 컨테이너 `.Image`, 곧 Dagster 올림), render의 env
       전부(공용 URL 앵커, heartbeat tolerance, `*_DIGEST`), command·entrypoint가 같고, 돌며 재시작 중이 아니어야 한다.
       config hash는 쓰지 않는다: frozen render(`--env-file /dev/null`, stdin compose)와 평범한 render가 다르게 내서
       무조건 `up`은 매 재구축 plane을 다시 만들고 그동안 모든 테넌트의 webserver가 잠깐 끊긴다. (처음 판은 `*_DIGEST`만
       봐서 이미지·앵커·tolerance·command가 바뀐 release에서 낡은 plane이 살아남았다 — 재리뷰 MED.) daemon 확인은
       돌고 재시작 중이 아님까지다 — daemon health는 모든 code-server를 봐서 다른 테넌트에 묶인다.
     - **이 target만 기다린다(H1).** `--wait`를 쓰지 않는다 — plane의 healthcheck는 workspace의 location 전부와
       code-server 전부를 봐서, geo·weather의 code-server 하나가 내려가면 Map 배포가 실패하고 smoke 뒤에 뜨는
       pinvi-web까지 내려간 채로 남았다. 대신 webserver의 `workspaceOrError`에서 합류한 pinned location이
       `RepositoryLocation`이고 daemon 컨테이너가 도는지를 300초 상한 안에서 본다(넘으면 거부).
     - **반대 방향(M2).** `own`인 Map·PinVi의 location을 설치본 workspace가 적었거나 떠 있는 webserver가 싣고
       있으면, 무엇을 멈추기 전에 거부한다(own daemon이 뜨면 같은 schedule을 둘이 쏜다). webserver에 물을 수 없는데
       plane daemon이 돌면 판정할 수 없어 거부한다. 되돌리기는 창 스크립트
       (`scripts/dagster-shared-cutover.sh <target> rollback <sha>`)로 한다 — plane에서 먼저 내린다.
     - 모두 `own`이면 plane을 건드리지 않고 docker 호출도 더하지 않는다(파생 이전 지문과 같다). M2의 물음은 plane
       webserver에 대한 읽기 하나다.
   - **개정(2026-10-02, transport 합류): 형제 프로젝트(`external_project`)도 합류한다 — Manager로 옮겨 오지 않고(M-T
     없이).** compose가 그 저장소에 있으므로 Manager는 모양을 파생할 수 없다. 그래서 그 target의 `dagster.external`이
     모양을 **선언**한다(code-server·옛 webserver·daemon·gateway의 compose 서비스 이름, `--location-name`, literal `-p`).
     - 공용 workspace의 항목과 `dagster/code_location` 상한(transport 3, `kortraveltransport/run_group` 넷 각 1 — 옛
       instance 그대로, D3)은 그 선언에서 나온다. location 이름은 옛 workspace의 `kor-travel-transport` 그대로라 selector
       id가 두 instance에서 같다(전환 스크립트의 tick 범위 한정이 성립한다).
     - 선언과 실물의 일치는 **전환 때 효과로** 본다. 창 스크립트가 실행 중 code-server의 compose label(project·
       working_dir·config_files)로 그 프로젝트를 `--profile legacy-dagster`까지 렌더하고 같은 규칙으로 파생해 선언과
       대조한다. 어긋나거나 gRPC가 loopback이 아니거나 서비스가 `container_name`을 두면 펜스 전에 멈춘다. env 파일은
       label이 말하지 못해(배포 스크립트의 임시 파일) `EXTERNAL_ENV_FILE`로 받는다. code-server는 `--no-build`로
       다시 만들고 그 이미지가 호스트에 있어야 한다.
     - 이중 발화 가드(M1)의 소유자에 형제 프로젝트가 든다. 옛 서비스의 컨테이너는 compose 기본 이름
       (`<project>-<service>-1`)이다. 선언이 빠지면 그 location은 소유자가 없어 Map·PinVi 재구축이 거부한다(fail-closed).
     - 소비자 env는 그 저장소가 소유한다(`consumers` 금지). transport의 소비자(운영 UI, 다른 compose project
       `kor-travel-transport-admin`)는 이름 붙은 query만 자기 location으로 좁혀 보내고(`lib/dagster-scope.ts`), 전환
       **뒤에** 배포한다 — 그 전의 UI는 옛 webserver를 불러 다른 테넌트를 보지 못한다.
     - 형제 code-server도 공용 plane code-server 규칙(#456)을 지킨다 — `code-server start`, Manager 공용 probe 원문
       (`x-dagster-code-server-probe`)을 exec 형식으로, 같은 proxy heartbeat, `init: true`. 창 스크립트가 렌더끼리
       대조한다(저장소 사이에 SHA를 박지 않는다 — 효과로 본다).
     - transport의 **되돌리기는 지원하지 않는다**(소유자 결정 — 보장 없는 수동 best-effort). 창 스크립트의 `rollback`
       모드는 이 형제 프로젝트에 대해 검증하지 않았다(이전 release의 code-server는 `--location-name`이 없어 선언과의
       대조에서 멈춘다).
     - transport의 code-server는 `dagster code-server start`다(reload가 정의를 다시 읽는다 — Manager 쪽 전환은
       `fix/dagster-code-server-reloadable`). 창 스크립트의 파생은 `api grpc`와 `code-server start`를 모두 code-server로 본다.

### 근거

- 모든 target이 `own`인 동안 기존 서비스의 정의는 한 글자도 바뀌지 않는다. n150 실측(읽기 전용, live `.env`,
  sudo): 설치본 `08824b0`과 이 브랜치의 `docker compose config --hash '*'`가 기존 41개 서비스 전부 같고 새
  것은 셋(daemon·webserver·gateway)뿐이다. 설치가 어떤 컨테이너의 재생성도 걸어 두지 않는다.
- transport는 Manager 안으로 옮겨 온 뒤(M-T) `dagster` 필드 하나와 workspace의 파생 항목 하나로 합류한다 —
  location 이름이 custom이어도 `--location-name`을 읽는다. 상한 두 줄은 공용 `dagster.yaml`에 더한다(2단계).
  (2026-10-02 개정: M-T를 기다리지 않고 형제 프로젝트 그대로 합류했다 — 위 개정, `dagster.external` 선언.)

### 결과

- 전환 PR의 할 일이 테스트로 닫혀 있다. 빠뜨린 단계는 이름으로 빨갛다(참조 구현에서 한 단계씩 뺀 대조군).
- 공용 plane의 입구는 인증된 gateway 하나다. webserver는 loopback이고 서버 쪽 소비자는 그 loopback에 직접 붙는다.
- 한 테넌트의 location이 안 뜨면 공용 webserver가 unhealthy가 된다 — 그것이 의도다(가리지 않는다). gateway는
  webserver에 `service_started`로만 기대어 그때도 UI를 연다.

### 받아들인 위험 · 남은 것

- **`127.0.0.1:11002`는 인증이 없다(D2 + host network의 본성).** host network의 컨테이너는 전부 공용 webserver에
  인증 없이 닿는다 — 공용 plane의 모든 테넌트의 run·schedule을 읽고 mutation을 보낼 수 있다. 호스트 컨테이너를
  신뢰 경계 안으로 두는 오늘의 모델(Docker 그룹은 root 동급, ADR-20)과 같은 부류라 받아들였다. 대신 `internal`을
  가리키는 소비자는 브라우저의 GraphQL 원문을 넘기지 않아야 한다(이름 붙은 operation만 자기 location scope로 —
  weather는 PR #65의 `scopedDagsterRequest`가 그렇게 한다, 2026-09-30 확인). Manager가 그것을 코드로 알 수는 없어
  runbook 4번이 각 소비자가 **할 수 있는 것**을 직접 시도해 본다.

- Dagster OSS에는 RBAC가 없다. 합류한 code-server는 모두 공용 metadata 자격증명을 가지므로 다른 테넌트의 run
  기록을 읽고 바꿀 수 있다. 공용 instance라는 결정에 딸린 것이고 받아들였다.
- 소비자 URL의 앱 쪽 준비(location-scoped GraphQL, 계획 3.1~3.4)는 각 저장소의 PR이다. Map API의 host
  allowlist(`KOR_TRAVEL_MAP_API_DAGSTER_ALLOWED_HOSTS`)는 URL이 아니라 이 계약 밖이고, Map API가 클라이언트에
  돌려주는 공개 GraphQL URL은 이제 Basic Auth gateway 뒤다 — C7 게이트는 그 입구로 Basic Auth를 실어 붙는다(위
  개정: 비-브라우저 POST). Map API의 서버 쪽 호출은 내부 GraphQL URL(loopback)로 가르고 공개 URL은 보고용으로만
  남긴다(Map 저장소, `consumers`의 `internal`·`public/graphql`). Map 전환은 Map 전용 C6c 계약(보호 서비스 집합, pinned rebuild의 필요 서비스)도 바꿔야 한다.
- ~~Map·PinVi 전환 전에 pinned 재구축·C6c의 literal 집합을 스위치에서 파생하는 PR이 필요하다(위 9, M2).~~ 해제 — `runtime_topology`.
- 공개 host `dagster.digitie.mywire.org` → `192.168.1.14:11001`과 옛 hostname redirect는 저장소 밖(OPNsense)이다.


## ADR-55: Concierge는 공용 Dagster code server로 합류한다

- 상태: accepted
- 날짜: 2026-10-06
- 결정자: human, Codex

`conc`는 Dagster webserver/daemon을 새로 만들지 않고 shared-only family로 등록한다.
code location은 `ktc.dagster.definitions`, loopback gRPC는 `12603`이다. 기존 APScheduler는
`legacy-scheduler` rollback profile로 남고 기본 runtime/target에서 제외한다(2026-11-02 갱신: 그 profile
서비스는 소유자 지시로 compose·registry에서 지웠다 — journal 2026-11-02).
workspace는 registry/compose에서 유도하고 digest를 갱신한다. canonical child-health/incarnation
probe와 shared PostgreSQL instance를 그대로 사용한다. location limit 2와 각 Concierge job limit 1을
추가하며 기존 프로젝트의 cap을 바꾸지 않는다. shared-only의 webserver/daemon None은 허용하지만
own family 누락과 한쪽만 있는 legacy 정의는 계속 거부한다. candidate bind 허용 목록도 공유 instance
read-only bind를 명시한다. Map/PinVi pinned 재구축 정본의 기존 필드는 유지하고 추가된 서비스 관측만
갱신한다. 앱의 backend/generation 전환·drain은 Concierge CLI가 소유한다.
실제 운영 전환은 별도 창이며 이 변경의 격리 검증을 운영 설치 완료로 간주하지 않는다.


## ADR-56: C6c `env_file` 누출은 그 파일의 loader 모두가 원본에서 받지 않는 값이다

- 상태: accepted
- 날짜: 2026-10-07
- 결정자: human, Claude

**문제.** ADR-55로 Concierge API/MCP/공유 Dagster code server가 `${KOR_TRAVEL_CONCIERGE_REPO_DIR}/.env`를
다시 읽게 되자, `validate_compose_candidate_protected_values`의 `env_file` 내용 스캔이 모든 Map/PinVi
pinned 재구축을 `prebuild_snapshot`에서 "compose candidate env_file leaks C6c data for
kor-travel-concierge-api"로 거부했다. 그 스캔은 Manager `.env`의 **모든** 민감 값(55개)을 C6c 데이터로
보았고, Concierge `.env`에는 그중 두 묶음이 정당하게 있었다 — 여러 서비스가 공유하는 VWorld browser key
(`VWORLD_SERVICE_KEY`·`KOR_TRAVEL_GEO_V2_API_KEY` = Manager의 `NEXT_PUBLIC_VWORLD_API_KEY`·
`KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY` 등 6개 이름)와 Concierge UI 자신의 auth 값 세 개
(`KTC_ADMIN_PASSWORD_HASH`·`KTC_UI_SESSION_SECRET`·`KTC_ADMIN_PROXY_SECRET`). 두 번은 `REPO_DIR` 줄을
꺼서 우회했지만 Concierge는 그 `.env`가 필요하다.

**결정.** `env_file` 내용에서 누출로 보는 값은 원본(설치된 release의 `.ktdm-release-compose.yml`)의 `env_file`
경로마다 파생한다(`compose_references.env_file_secret_values_by_path`). 파일 하나는 그것을 읽는 서비스(loader)
**모두**에게 같은 내용을 주므로 허용은 다음 셋의 합이다.

1. 모든 loader가 원본에서 받는 값의 **교집합**. "받는다"는 environment·command·entrypoint 자리만 센다
   (image·container_name·build·ports·healthcheck는 Compose가 쓰고 끝난다). DSN 안의 비밀도 받은 것이다.
2. 같은 checkout **가족** 중 그 파일을 읽지 않는 서비스(BFF UI)가 받는 값 가운데, 가족 밖 어느 서비스도 원본의
   어느 자리에서도 받지 않는 값 — 그 checkout만의 비밀이다(UI auth 세 값, BFF backend key).
3. 원본이 `NEXT_PUBLIC_*` 컨테이너 env key·build arg에 두는 값 — 브라우저 번들에 실리는 공개 값이다(VWorld key).

가족은 경로가 뿌리를 둔 변수 하나(대개 `*_REPO_DIR`)를 build context나 `env_file` 경로로 쓰는 원본의 서비스다
(Concierge: API·MCP·공유 Dagster code server·UI — legacy scheduler는 2026-11-02에 지웠다). 경로의 변수가 하나가 아니거나, 가족이 다른
뿌리를 함께 쓰거나, 가족에 C6c 보호 서비스(topology에서 파생한 Map/PinVi 필수 집합)가 있으면 fail-closed로
거부한다. 내용 스캔은 값을 percent-decoding해서도 본다. 원본에 없는 `env_file` 자리는 종전대로 전체 집합이다.

**택하지 않은 것.** (a) 보호 집합을 "Map/PinVi 소유 키"로 좁히기 — 소유를 이름 접두사나 서비스 표로 적어야
하고(리터럴 결박), Geo·Weather·Manager 자신의 비밀이 보호 밖으로 떨어진다. (b) topology의 "non-C6c tenant"
면제 — 면제된 가족의 `env_file`은 Map DB password까지 실어도 통과한다. (c) 첫 판의 "가족 누구든 받는 값"
합집합 — 적대 리뷰 MED-1: 공유 Dagster plane password(전 tenant run 기록)를 code server만 받는데, 같은
`.env`를 읽는 MCP(`0.0.0.0`, 기본 인증 꺼짐)에게도 흘러간다. 교집합이 그것을 막는다.

**결과.** n150 실측(키 이름만): 55개 보호 값 중 Concierge `.env`에 허용되는 값은 6개다 — VWorld(공개, 6개 이름),
Concierge UI session secret·admin hash·admin proxy secret(가족 전용), Concierge API key
(`KOR_TRAVEL_CONCIERGE_API_KEYS`·`..._BACKEND_API_KEY`가 같은 값, 네 loader 공통), Concierge app DB password
(네 loader의 DSN 안). 공유 Dagster app password를 포함한 49개 값은 누출이다. 설치된 compose와 실제 Concierge
`.env`는 통과하고, 같은 `.env`에 공유 Dagster password를 더하면(메모리 안) 거부된다. 설치된 `42ffc553` 코드는
같은 후보를 위 메시지로 거부한다(resolved 검사는 양쪽 모두 통과).

## ADR-57: weather Web은 host 포트 `12205`에서 듣는다 — 141xx 대역 밖의 의도된 예외

- 상태: accepted (repo-level 설정·문서 변경만 이 변경의 범위 — n150 재배포는 별도 단계)
- 날짜: 2026-10-08
- 결정자: 사용자(소유자), Claude

### 컨텍스트
OPNsense HAProxy의 weather backend는 `192.168.1.14:12205`를 가리킨다. 소유자는 HAProxy를 그대로
두고 weather Web을 그 포트에 직접 붙이라고 지시했다("weather 웹을 12205 포트로 설정"). 그때까지
weather Web(`kor-travel-weather-web`)은 `14105`에서 들었다 — ADR-47은 "HAProxy가 `14105`를
가리키므로 포트를 재배정하지 않는다"고 적었지만, 그 전제는 지금 HAProxy 설정과 맞지 않는다.
`12205`는 ADR-48(2026-09-21)이 Grafana를 `12104`로 옮기며 비운 자리다. 2026-10-08 n150 `ss -ltn`
실측에서 `12205`를 듣는 프로세스는 없고(Grafana는 `12104`), n150 Manager `.env`에는
`KOR_TRAVEL_WEATHER_WEB_PORT` 재정의가 없다(compose 기본값이 그대로 적용된다).

### 결정
- `KOR_TRAVEL_WEATHER_WEB_PORT`의 기본값을 `14105` → `12205`로 바꾼다.
- `network_mode: host`에서는 `ports:`가 버려지고 이미지 CMD(weather `deploy/Dockerfile.web`)가
  `--port 14105`를 굽는다. 그래서 compose가 `command:`로 CMD를 같은 모양
  (`npm run start -- --hostname 0.0.0.0 --port ${KOR_TRAVEL_WEATHER_WEB_PORT:-12205}`)으로 덮는다.
  `ports:`·registry(`config/docker-targets.yml`의 `connection`·`expected_ports`)·weather API의
  `KOR_TRAVEL_WEATHER_CORS_ORIGINS` 기본값의 loopback origin도 같은 변수/값을 따른다.
- 이 포트는 weather 대역(`14100-14199`) 밖의 의도된 예외다(`docs/ports.md` "weather Web의 대역 예외").

### 근거
- 소유자가 HAProxy 쪽 값을 유지하고 목표 포트를 명시했다.
- 이미지 CMD를 바꾸는 것은 weather 저장소의 일이고, host 모드에서 listen 포트를 바꾸는 유일한
  compose 수준 수단은 프로세스 인자다. npm `start` 스크립트(`next start --hostname 127.0.0.1
  --port 14105`)에 `--` 뒤로 붙인 인자가 이긴다 — 이미지 CMD 자신이 이미 이 방식으로 `0.0.0.0`을 얻는다.

### 결과(긍정)
- HAProxy 설정 변경 없이 공개 weather Web이 n150의 `12205`로 닿는다(재배포 후).
- 포트가 변수 하나(`KOR_TRAVEL_WEATHER_WEB_PORT`)에서 command·`ports:`·CORS 기본값으로 함께 풀린다.

### 결과(부정)
- `14105`를 가정한 북마크·외부 규칙은 재배포 뒤 닿지 않는다.
- weather 이미지 CMD의 인자 모양(`npm run start -- …`, WORKDIR `/app`)이 바뀌면 이 command도 함께
  바꿔야 한다. 이미지 쪽 `EXPOSE 14105`는 host 모드에서 의미가 없다.
- `gra` target 이름의 대역(`12200-12299`) 안에 다른 target의 포트가 생긴다.

### 확인하지 않은 것
- n150의 weather Web 컨테이너는 Manager 재설치 + `kor-travel-weather-web` 재생성 전까지 계속
  `14105`를 듣는다. 이 ADR·브랜치는 live 서비스를 건드리지 않았다.
- weather Web의 `WEATHER_UI_PUBLIC_ORIGIN`(CSRF origin)은 공개 HTTPS origin이라 포트와 무관하다고
  보았지만 재배포 뒤 로그인으로 확인해야 한다.

### cutover(n150)
- 이 ADR 전에 임시 방편으로 systemd 유닛 `weather-web-port-12205.service`를 두었다. 이 유닛은 iptables
  nat PREROUTING `REDIRECT 12205→14105`를 걸고 enable 상태다. 웹을 재생성하기 **직전**에
  `systemctl disable --now weather-web-port-12205.service`를 실행하고 유닛 파일을 지운다.
  - `stop`만 하면 enable이 남아 재부팅 뒤 규칙이 되살아난다. 그러면 LAN 트래픽이 아무도 듣지 않는 14105로 간다.
- 재생성은 `up -d --no-deps kor-travel-weather-web`으로 한다. CORS 기본값이 바뀌어 weather API의
  config-hash도 달라지므로, `--no-deps`가 없으면 API까지 재생성된다.


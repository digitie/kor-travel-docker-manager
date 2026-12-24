# 대시보드 UI — 에이전트 레퍼런스

현재 Docker 원장은 해당 Manager 호스트에서 실행/재시작 중인 항목을 기본 표시한다. 중지 항목은 `중지 항목 포함`으로 펼치며 미생성 선언과 다른 호스트의 HTTP 관측은 로컬 실행 수에 섞지 않는다. 미등록 실행 컨테이너는 `읽기 전용`이며 개별·그룹 제어와 설정 변경 대상이 아니다. 실제 컨테이너/이미지 정리는 이 표시 변경의 일부가 아니다. host network에는 추정 포트 대신 네트워크 방식을 표시하고 Docker healthcheck 실패를 정상 실행과 구분한다.

**대상 독자**: 프론트엔드를 고치는 에이전트와 운영자.
**정본 관계**: 설계 의도와 우선순위는 [`ktdctl-ui-migration.md`](ktdctl-ui-migration.md)
P0·P7, 디자인 토큰과 룩앤필은 [`design-system.md`](design-system.md)와
[`DESIGN-RULES.md`](DESIGN-RULES.md). **이 문서는 "화면이 무엇을 약속하는가"와
"고칠 때 무엇을 깨뜨리면 안 되는가"를 다룬다.**

구현: `frontend/src/components/`, `frontend/src/lib/`

현재 화면의 셸은 `@kor-travel/ui` 0.2.6 `AdminShell`이다. 1024px 이상은 좌측 rail(16rem,
접으면 4rem 아이콘)이고, 그 아래는 한 줄 상단 바의 메뉴 버튼으로 여는 좌측 drawer다. 상단 바에는
"영역 - 페이지" 제목(`Docker Manager - 홈`, 문서 제목도 같다)만 두고 앱 설명 문구는 두지
않는다. 페이지 설명은 같은 줄에 작게 말줄임으로, 동작은 오른쪽에 두며 좁은 폭에서는 아이콘 버튼만
남긴다. 페이지 이름은 공용 `ADMIN_HOME_MENU_LABEL`에서 파생하고, 같은 문서 앵커(`#service-ledger` 등)는
페이지가 아니므로 제목을 바꾸지 않는다. 접힘 저장 키 `kor-travel-docker-manager:sidebar-collapsed`의
기존 `"1"`/`"0"` 형식을 그대로 이어 쓴다. 내부 저장소·컨테이너·target 식별자는 운영 계약을 위해
기존 값을 유지한다.

버튼 상태 규칙(FS-7.8): base 층에는 요소 기본값과 키보드 포커스 outline 하나(2px, offset 2px,
`--kt-focus`)만 둔다. 입력·선택·여러 줄도 같은 outline 하나이며 앱 쪽에서 포커스 테두리 색·ring을 덧대지 않는다
(`e2e/field-focus.spec.ts`). 컴포넌트 클래스(`.ops-button` 등)는 hover·active에서 테두리 두께·그림자를
바꾸지 않고, 누름 이동은 공통 Button의 1px 하나만 쓴다. `e2e/admin-shell.spec.ts`가 1280·390px에서
변형별 상태를 계산값으로 단언한다.

---

## 0. 이 UI의 설계 원칙

이 대시보드의 사용자는 **비전문 관리자**다. 그 전제에서 나온 규칙이 아래 셋이고,
새 화면을 추가할 때도 그대로 적용한다.

1. **개발자 어휘를 화면에 그대로 내보내지 않는다.** Docker 상태 원문, 내부 role
   식별자, raw JSON, sha256 다이제스트는 사람 말로 번역하고 원문은 `title`이나 접힌
   상세로 보존한다. 버리지는 않는다 — 운영자가 붙여넣어야 할 때가 있다.
2. **파괴적이거나 범위가 넓은 조작은 누르기 전에 범위를 보여 준다.** 이 시스템의
   컨테이너는 서로 의존하므로 하나를 멈추면 딸려 멈추는 것이 있다. 그 사실을 실행
   후에 알게 하면 안 된다.
3. **할 수 없는 일은 처음부터 할 수 없게 보인다.** 서버가 거부할 입력을 편집하게
   해 놓고 저장 시점에 거절하는 것은 함정이다. 읽기 전용으로 렌더하고 이유를 쓴다.

---

## 1. 오류 표시 계층 — 새 mutation을 추가할 때 반드시 쓴다

`window.alert()`로 raw 응답 본문을 띄우지 않는다. 경로는 셋이다.

```
apiJson 실패
  └─ ApiError (lib/api.ts)          응답 본문을 파싱해 code / serverMessage / raw 보존
       └─ humanizeError(err, 동작명)  (lib/errors.ts) → { title, hint, raw }
            └─ errorToast(...)        (components/Toast.tsx) → ToastStack
```

- `ApiError`는 FastAPI의 `{"detail": ...}`를 문자열·객체 양쪽 형태로 파싱한다.
  **파싱에 실패해도 예외를 던지지 않는다** — 오류 표시 경로가 다시 오류를 내면 화면이
  아무 말도 못 하게 된다.
- `lib/errors.ts`의 `CODE_MESSAGES`는 백엔드 계약 코드
  (`services/c6c_deployment.py`와 `api/routes.py`의 `RUNTIME_PIN_*`가 소유)의 한국어
  번역이다. 새 계약 코드를 백엔드에 추가했다면 여기에도 추가한다. **매핑이 없어도 상태
  코드 기반 문구로 떨어지므로 표시가 깨지지는 않는다.**
- 모달 안에서는 토스트 대신 `RuntimePinPanel`의 `InlineError`처럼 그 자리에 표시한다.
  토스트 스택은 `DashboardClient`가 소유하므로 모달이 자기 실패를 화면 구석으로 보내면
  방금 누른 버튼 옆이 비어 보인다. 문구는 여전히 `humanizeError`가 만든다.
- 성공 알림은 `successToast(제목, 설명)`. 성공은 6초 뒤 자동으로 사라지고 **실패는
  사람이 닫을 때까지 남는다**(읽기 전에 사라지면 안 된다).
- 실패 토스트의 "자세히"에 원문이 접혀 있다. 이것이 운영자가 이슈에 붙여넣을 값이다.

**새 mutation 체크리스트**: `onSuccess`에 `pushToast(successToast(...))`,
`onError`에 `pushToast(errorToast(humanizeError(err, '동작명')))`. `alert()` 금지.

---

## 2. 라벨 규약

| 대상 | 헬퍼 | 원문 보존 |
|---|---|---|
| 컨테이너 상태 | `statusLabel(status)` | `title` 속성 |
| 컨테이너 role | `roleLabel(role)` | `title` 속성 |
| 컨테이너 표시명·아이콘 | `getContainerPresentation(container)` | — |
| 상태별 색·점 | `getStatusConfig(status)` | — |

넷 다 `lib/containerPresentation.ts`에 있다(`ContainerStatus` 타입도 같은 파일).
바이트·시각 포맷터는 `lib/format.ts`다. 새 상태값·role이 백엔드에 생기면 매핑을
추가한다. **매핑에 없으면 원문을 그대로 보여 주므로 화면이 비지는 않는다.**

컨테이너 상세 모달의 `리소스` 탭은 백그라운드 Docker stats 캐시를 읽어 CPU·메모리·블록
I/O 델타와 누적값·네트워크 송수신 바이트와 패킷 및 오류·PID 현재값과 제한·마지막 샘플
시각을 보여 준다. stats가 없거나 컨테이너가 정지된 경우에는 0을 정상값처럼 표시하지 않고
수집 대기 문구를 표시한다. 네트워크 인터페이스별 누적값과 컨테이너 상태·healthcheck·
재시작 횟수·종료 코드·생성/시작/종료 시각은 Prometheus의 `/metrics`에서도 같은 관측
캐시를 사용한다. 컨테이너 재생성으로 Docker ID가 바뀌면 새 인스턴스의 stats가 수집될 때까지
이전 인스턴스 값을 반환하지 않는다. Docker가 종료 코드나 PID 제한을 제공하지 않는 경우에는
해당 샘플을 생략하고 `*_available` 게이지로 구분한다.

`roleLabel`과 `getContainerPresentation`은 **분기 순서가 곧 우선순위다.** 넓은
패턴(`api`, `ui`)을 먼저 두면 좁은 패턴이 도달하지 못한다 — `geocoder-api`가 `-api`에
먼저 걸려 "지오코더"가 영원히 나오지 않는다. 순서를 바꾸기 전에 그 사실을 확인하라.

---

## 3. 조작 UI의 확인 규약

| 조작 | 확인 방식 | 근거 |
|---|---|---|
| start | 없음 | 되돌리기 쉽고 영향이 없다 |
| stop / restart | 영향받는 target 목록을 세어 확인 | 의존 서비스가 딸려 멈춘다 |
| 설정 저장 | 변경 diff 미리보기 | 무엇이 바뀌는지 보여 준다 |
| 설정 원복 | 문구 확인 | 컨테이너가 재생성된다 |
| target 전체 재시작 | 대상 이름을 나열해 확인 | 순차 재시작이라 중간 실패가 가능하다 |
| `ensure`(target 재생성) | 대상 서비스 수 + DB 포함 시 경고 | `ContainerDetailModal.runEnsure`가 원형 |

**target 단위 일괄 재시작**은 신규 엔드포인트 없이 컨테이너 제어 API를 순차 호출한다.
각 호출이 기존 C6c 락을 그대로 통과하므로 서버 계약을 우회하지 않는다. 중간 실패는
컨테이너별 토스트로 알리고 나머지는 계속 진행한다 — 하나 실패했다고 나머지를 중단하면
"절반만 재시작된 상태"의 원인을 알기 더 어려워진다.

---

## 4. 앱별 상태 그룹 — 전이 폐포 함정

`GET /api/v1/targets`의 `containers`는 **target이 직접 소유한 목록이 아니라
`depends_on` 전이 폐포**다. 그래서 공용 인프라(PostgreSQL, RustFS, Prometheus…)가 여러
target에 중복 등장하고, "첫 매치"를 쓰면 `dependency_order`가 좁은 것부터 나열된다는
우연에 기대게 된다.

**컨테이너마다 가장 좁은(= `containers` 길이가 최소인) target에 한 번만 배정한다.**
`containerGroups`와 `detailTarget`이 같은 규칙을 쓴다. 새로 그룹을 만들 일이 있으면
이 규칙을 복제하지 말고 기존 계산을 재사용하라.

---

## 5. CLI 전용 작업의 화면 표현

이 관리도구에는 의도적으로 CLI에만 남긴 작업이 있다(파괴적 재구축, pin 회전, secret
회전, 백업 정리 등 — 근거는 `ktdctl-ui-migration.md` P8). 비전문 관리자에게는 "SSH에서
뭘 치라는 건지"가 그 자체로 장벽이므로, **CLI 전용 결정마다 실행할 명령 원형을 화면에
둔다.**

`components/CopyableCommand.tsx`를 쓴다. 자체 복사 버튼을 새로 만들지 마라.

```tsx
<CopyableCommand
  command="sudo -n backend/.venv/bin/ktdctl pin verify"
  label="고정 상태 점검"
  hint="0을 반환해야 재구축을 시작할 수 있습니다."
/>
```

`navigator.clipboard`는 비보안 컨텍스트에서 없을 수 있다. 실패해도 명령 텍스트는 그대로
보이므로 조용히 무시한다 — 복사 실패로 오류 토스트를 띄우지 않는다.

### 5-0. 실행할 수 없는 것은 판정해서 준다

`rebuild-pinned`처럼 **backend가 물리적으로 실행할 수 없는** 작업에는 버튼을 두지
않는다. 대신 화면이 "지금 눌러도 되는가"를 판정하고 실행할 명령을 준다
(`GET /api/v1/pinned-rebuild/preflight`, `SourceStatusPanel`의 "재구축 실행").

비전문 관리자에게 실제 장벽은 "SSH로 가라"가 아니라 **"가서 무엇을 쳐야 하고, 지금
쳐도 되는지"**다. 차단 사유를 사람 말로 보여 주고 정확한 명령을 복사하게 하면 그 장벽이
사라지면서도 파괴적 실행의 마찰은 그대로 남는다.

- **차단 상태에서도 명령을 숨기지 않는다.** 무엇을 실행하려던 것인지 보이지 않으면
  차단 사유와 연결 짓기 어렵다. 대신 "해소 전에는 실행하지 마세요"라고 쓴다.
- **차단이 아닌 것을 차단으로 만들지 않는다.** 옛 terminal 기록(`blocked_pinsets`)은
  ADR-51 뒤 재구축을 막지 않고 경고로만 남는다 — 화면도 "거부"로 쓰지 않는다(root 검증이
  필요하다는 "확인하지 못한 것"으로 보여 준다). journal 재개 경고(`attention` 상태)는
  재개가 없어지면서 ADR-51 B3에서 지웠다.
- **판정 근거를 하나라도 잃으면 초록불을 켜지 않는다.**

### 5-1. 요청-적용 2-step — 화면이 할 수 있는 최대치

pin 회전처럼 **backend가 물리적으로 실행할 수 없는** 조작은 CopyableCommand만 두고
끝내지 않는다. 화면은 *무엇을 바꾸고 싶은지*를 기록하고(요청), 적용은 root CLI가 한다.
`RuntimePinPanel`의 "버전 변경 요청" 폼이 원형이며 계약은
[`runtime-pin-registry.md`](runtime-pin-registry.md) §7-1이다.

이 패턴을 복제할 때 지킬 것:

- **요청 폼은 서버가 받을 수 있을 때만 보여 준다.** `status !== 'ok'`이거나 이미 대기
  요청이 있으면 폼을 렌더링하지 않는다. 눌러 본 뒤에야 거부를 알게 하면 안 된다.
- **아무것도 바뀌지 않았다고 명시한다.** 버튼 문구는 "적용"이 아니라 "변경 요청 기록"이고,
  폼과 대기 카드 **양쪽에** 적용 명령을 함께 둔다(`RuntimePinPanel`의 `applyCommand`).
- **폼을 숨길 때는 이유를 함께 남긴다.** `status !== 'ok'`이면 폼 대신 "왜 지금은 받을 수
  없는지"와 해소 명령을 그 자리에 보여 준다. 아무 말 없이 사라지면 "왜 못 바꾸지"만 남는다.
- **화면에서 손댈 수 없는 상태에는 CLI 탈출구를 준다.** 요청 파일이 손상되면 id를 알 수
  없어 취소 버튼을 만들 수 없다 — 그때는 `pin clear-pending --force --confirm`을 준다.
- **서버 검증을 화면에서 복제하되 대체하지 않는다.** 40-hex 검사는 즉시 피드백을 위한
  것이고, 판정은 백엔드가 다시 한다.
- **공개되는 입력은 그 사실을 입력칸 옆에 쓴다.** 회전 사유는 world-readable 사본에
  그대로 실리므로 비밀을 적지 말라고 명시한다.
- **무효가 된 요청을 적용 가능한 것처럼 보이지 않게 한다.** 백엔드가 `stale`을 주면
  카드 색과 문구를 바꾸고 적용 명령 대신 폐기 명령을 준다.

---

## 6. 패널 추가 규약

기존 패널: `AdminSettingsPanel`, `BackupHistoryPanel`, `RuntimePinPanel`,
`SourceStatusPanel`, `ContainerDetailModal`.

**관측 전용 행은 새 패널을 만들지 말고 `SourceStatusPanel`에 붙인다.** 재구축 사전
점검(`/api/v1/deployment-readiness`)이 그 예다 — 설계 문서는 pin 패널을 선행으로
적었지만, pin 패널은 M5 이후 mutation 패널이 됐고 관측 행은 이미 여기에 `Row` /
`VerdictIcon` 기계가 있다. 단, **쿼리는 분리한다**: 한 엔드포인트의 실패가 나머지 행을
같이 가리면 안 된다.

새 패널을 만들 때 `RuntimePinPanel.tsx`를 원형으로 삼는다. 지켜야 할 것:

- `'use client'`, `OpsDialog`와 `ops-modal` 클래스, 의미 있는 `aria-label` 또는 `aria-labelledby`.
- 포털·Escape·포커스 가두기는 공통 Radix Dialog가 담당한다. 별도 전역 키 리스너를 만들지 않는다.
  조건부 패널의 호출 버튼 복귀는 `OpsDialog`가 보존한다. 파괴적 확인은 Common `usePanelConfirm`의 공통
  AlertDialog로 범위를 표시하고 승인한 경우에만 기존 mutation을 호출한다.
- `useQuery({ retry: false })`. 400/409류 영구 오류를 재시도하면 `isLoading`이 수 초
  유지돼 "로딩 중"으로 오해하게 만든다.
- 진입점은 두 곳에 등록한다: `AppShell`의 내비게이션과 커맨드 팔레트(⌘K).
- 읽기 전용 패널은 제목에 "(읽기 전용)"을 쓰고, mutation이 CLI 전용이면 그 명령을
  `CopyableCommand`로 함께 준다. 요청-적용 2-step(§5-1)을 붙이면 그 패널은 더 이상
  읽기 전용이 아니므로 제목의 "(읽기 전용)"을 떼고 무엇이 기록되는지 부제에 쓴다.

---

## 7. 상태 표시의 정직성 규약

값을 모를 때 그럴듯한 값을 보여 주지 않는다. 백엔드가 `unknown`/`degraded`/`stale`을
반환하면 화면도 그대로 "확인 필요"로 표시하고, 확인 방법(SSH 명령)을 함께 준다.
`RuntimePinPanel`이 이 패턴의 원형이다 — 자세한 상태 의미는
[`runtime-pin-registry.md`](runtime-pin-registry.md) 7절.

**검사하지 않기로 결정한 항목도 화면에 남긴다.** `GET /api/v1/deployment-readiness`의
`unavailable_checks`가 그것이고, `SourceStatusPanel`의 "재구축 사전 점검"이 이유까지
그대로 표시한다. 숨기면 남은 항목이 전부인 것처럼 읽혀 "전부 확인됨"이라는 잘못된
안심을 준다.

**경고를 차단으로 승격하지 않는다.** readiness의 `warn`/`unknown`은 "확인 필요"로,
`missing`만 빨간 "지금 재구축하면 실패합니다"로 표시한다(`READINESS_LEVEL` 매핑).
전부 빨갛게 칠하면 진짜 차단 항목이 묻힌다. 대신 **`warn`이 있으면 요약 옆에 건수를
적는다** — 초록 요약 아래에 묻어 두면 스크롤하지 않는 사람은 영영 못 본다.

**캐시된 값은 캐시라고 말하고, 새로고침은 실제로 다시 관측해야 한다.** readiness는 서버에
30초 TTL 캐시가 있다. 화면이 그 사실을 숨기면, SSH에서 조치한 운영자가 새로고침을 몇 번
눌러도 같은 차단 문구를 보고 "조치가 실패했다"고 결론짓는다. `?refresh=true`로 TTL을
건너뛰고, 캐시된 값일 때는 관측 시각을 함께 쓴다.

---

## 8. 이 영역을 고칠 때의 체크리스트

- [ ] 새 mutation에 `alert()`를 쓰지 않았고 성공·실패 토스트가 있다.
- [ ] 새로 노출한 서버 값에 개발자 어휘(원문 상태, raw digest, JSON)가 그대로 있지 않다.
- [ ] 파괴적·광범위 조작에 범위를 보여 주는 확인이 있다.
- [ ] 서버가 거부할 입력은 편집 가능하게 두지 않았다 — 계약이 값을 고정한 환경변수는
      백엔드가 `config.locked_env`로 알려 주며, 편집기는 그것을 읽기 전용으로 만든다.
- [ ] 새 패널이 ESC·포커스·`aria-*`를 갖췄고 진입점 두 곳에 등록됐다.
- [ ] `npm run type-check`, `npm run lint`, `npm run build` 통과 (WSL에서 실행).
- [ ] 화면 변경은 n150 live에서 확인했다(Playwright는 n150 Linux 우선).

## 9. 로그아웃 중 읽기와 소켓의 경계

로그아웃 시작부터 인증 재조회가 끝날 때까지 대시보드의 보호된 읽기와 상태·로그
WebSocket을 비활성화한다. 기존 containers 요청은 AbortSignal로 취소하고 취소 완료 후
로그아웃 POST를 보낸다. 성공 뒤 인증 재조회로 로그인 화면에 전환하고, 요청 실패 뒤에는
실제 세션을 다시 확인하여 살아 있는 세션의 관측을 복구한다. 가짜 미인증 성공이나 401
무시는 사용하지 않는다.

기존 source는 onSettled에서 WebSocket 연결 상태를 먼저 false로 바꾸고 auth 재조회를
기다렸다. 그 사이 기존 authenticated=true가 남아 HTTP 폴링이 다시 켜질 수 있었다.
구현은 그 전환을 별도 pending 상태로 막는다. containers·targets·disk-usage·metrics-history
읽기는 query의 AbortSignal을 fetch에 전달하고 POST 전에 취소를 기다린다. 인증 재조회가
실패하면 이전 캐시로 관측을 재개하지 않고 오류를 표시하며 로그아웃 재시도는 허용한다.
이 범위는 DashboardClient가 소유한 읽기와 상태·로그 소켓이며 이미 서버에서 시작된
관측 연산을 강제 종료한다는 보장은 아니다. API·세션 서버 정책은 바꾸지 않는다.

실제 QueryClientProvider와 제어된 fetch/인증 Promise/소켓 회귀 9개, frontend 전체44개,
타입 검사·lint·build와 backend Ruff를 확인했다. backend 전체 pytest와 실제 배포/UI는
수행하지 않았다. 패널이나 다른 사용자의 이미 진행 중인 작업 취소 기능을 추가하지 않았다.
root의 공개 UI r9 결과는 46/48이며 Cookie Strict와 로그아웃 중 containers 401 집계가
남았다. 이 변경은 쿠키 정책이나 하니스 기준을 완화하지 않으며 실제 UI 재검증은 root가
수행한다.

로그아웃 뒤 인증 재확인이 실패해 관측 차단이 남은 상태에서, 후속 인증 만료로 로그인
화면이 표시될 수 있다. 새 로그인 성공 때도 auth-me 재조회가 authenticated=true로 확인된
경우에만 그 표식을 해제한다. 재조회 오류·미인증 응답은 해제하지 않는다. 최초 구현의
재로그인 후 차단 잔존 P2를 실제 QueryClient/로그인 폼 회귀로 재현한 뒤 수정했으며,
기존 실패·검증 이력은 journal에 보존한다.


앱 로그아웃 버튼의 pending 비활성화만으로는 빠른 명령이나 같은 렌더 프레임의 두 번째
실행을 막을 수 없다. 두 진입점은 같은 동기 in-flight ref를 먼저 획득한 뒤 mutation을
시작한다. 인증 재확인까지의 성공·오류 처리가 끝난 finally에서만 ref를 해제하므로,
POST만 끝나고 인증 확인이 진행 중인 틈에도 새 로그아웃은 보내지 않는다. 재확인 실패 시
읽기 차단 표식은 유지하되 in-flight ref는 해제하여 다음 의도적인 재시도는 허용한다.
기존 새 로그인 후 authenticated=true 확인에 따른 관측 회복 정책은 그대로다.

독립 리뷰에서 버튼→빠른 명령의 중복 POST 뒤 첫 요청의 settle가 두 번째 요청 중
관측을 다시 켜는 반례를 확인했다. 동일 실제 QueryClient 회귀에서 원본7PASS+신규2FAIL,
수정 뒤9PASS이며 같은 프레임의 빠른 명령 두 번도 요청 하나만 생성한다. 기존8ff8 후보
빌드와 이 추가 source 수정을 구분하며, 배포 전 새 후보 빌드와 두 독립 closure/정식 n150
UI는 후속이다. WSL의 원46/48 실패를 정식 환경 수용이나 이번 수정의 UI 성공으로 세지 않는다.

Docker 목록 탐색에 실패하면 inventory_complete=false를 전달하고 화면에 관측 실패 안내를 표시한다.
미등록 컨테이너는 상세 조회 실패 시에도 읽기 전용을 유지한다. 오류 집계는 Docker의 error·dead와
health의 unhealthy를 포함한다. 실행 중이면서 health가 실패한 항목은 실행 수와 오류 수 양쪽에 포함된다.
미등록 통계는 Docker ID가 바뀌면 I/O 기준값을 초기화하고, 탐색 실패·데몬 단절 시 이전 값을 정상 통계로 재사용하지 않는다.
Docker SDK 탐색·상세 조회는 수집 루프의 이벤트 스레드 밖에서 수행한다.

Docker SDK의 sparse 목록은 단일 Name 대신 Names 배열을 줄 수 있어 Container.name이 None이다.
발견 코드는 Names의 컨테이너 이름을 해석하며, 이름이 전혀 없으면 불완전 관측 경로로 보낸다.
이 계약은 실제 SDK Container 모델을 사용하는 회귀로 확인한다.

공개 링크는 호스트의 KTDM_PROD_URL_*에서 도메인을 읽고, 선택적인 prod_url_path로 브라우저 진입 경로를 붙인다.
API origin을 쓰는 소비자의 설정은 바꾸지 않는다. RustFS 콘솔·cAdvisor·API docs/health처럼 루트가 진입 화면이 아닌 경우에 사용한다.
observed_public_url_envs는 발견된 읽기 전용 컨테이너 이름에 공개 링크 환경변수를 연결할 뿐, 제어 registry에는 추가하지 않는다.
내부 전용 백엔드·gRPC code-server·daemon에는 공개 URL을 추측해 붙이지 않는다.

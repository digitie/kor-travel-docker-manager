## 2026-12-17 — 알림과 성능 차트를 Common 부품으로 교체 (1단계)

- `Toast.tsx`의 자체 타이머·닫기를 Common `@kor-travel/toast`(Radix Toast namespace) 1.4.0으로 옮겼다. 성공 6초 자동 닫힘·최근 3개 유지·`자세히` 원문은 그대로다. hover/포커스 중 타이머 정지, 스와이프 닫기, 스크린리더 알림은 Radix가 맡는다. 실패 알림은 예전처럼 X로만 닫힌다 — Radix는 Escape를 최상위 레이어(새로 뜬 알림)가 먼저 받으므로 실패 알림에서는 막았다. 그동안 그 아래 대화상자는 Escape로 닫히지 않는다(실패 문구를 잃는 것보다 낫다). 원문 `pre`는 Radix가 막은 선택을 되살리고 끌기가 스와이프 닫기로 번지지 않게 했다.
- `common-artifacts.json`은 Common `51a7a81`의 정본 `frontend-artifacts.json`과 같게 맞췄다(옛 toast 0.1.15 항목 교체).
- 컨테이너 성능 이력 차트를 recharts에서 Common `EChartsLineChart`(echarts 6.1.0 + peer motion 14.13.0)로 바꾸고 recharts 의존성을 지웠다. Common 툴팁은 축 값·숫자를 원문 그대로 보이므로 `buildMetricChartModel`이 시각 문자열, 유효숫자 세 자리, I/O의 2진(1024) 단위 선택(`formatBytes`와 같은 이름)을 미리 끝낸다.
- `notifications`(sonner 표현 props)는 Manager가 sonner를 쓰지 않아 해당 없음.

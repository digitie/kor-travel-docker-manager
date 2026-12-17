## 2026-12-17 — 알림과 성능 차트를 Common 부품으로 교체 (1단계)

- `Toast.tsx`의 자체 타이머·닫기를 Common `@kor-travel/toast`(Radix Toast namespace) 1.4.0으로 옮겼다. 성공 6초 자동 닫힘·실패는 사람이 닫을 때까지 유지·최근 3개 유지·`자세히` 원문은 그대로다. hover/포커스 중 타이머 정지, Escape·스와이프 닫기, 스크린리더 알림은 Radix가 맡는다. `common-artifacts.json`은 Common `51a7a81`의 정본 `frontend-artifacts.json`과 같게 맞췄다(옛 toast 0.1.15 항목 교체).
- 컨테이너 성능 이력 차트를 recharts에서 Common `EChartsLineChart`(echarts 6.1.0)로 바꾸고 recharts 의존성을 지웠다. Common 툴팁은 축 값·숫자를 원문 그대로 보이므로 `buildMetricChartModel`이 KST 시각 문자열, 반올림 값, I/O의 SI 단위 선택을 미리 끝낸다.
- `notifications`(sonner 표현 props)는 Manager가 sonner를 쓰지 않아 해당 없음.

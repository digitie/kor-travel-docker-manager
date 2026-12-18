import { MetricHistoryPoint } from '@/lib/containerPresentation';

/** 백엔드 metrics collector의 샘플 주기(초). 포인트 수 상한 계산의 기준이다. */
export const METRIC_SAMPLE_INTERVAL_SECONDS = 10;

/** 선택 기간(시간)이 담을 수 있는 최대 포인트 수. */
export function maxPointsForWindow(chartHours: number): number {
  const hours = Number.isFinite(chartHours) && chartHours > 0 ? chartHours : 1;
  return Math.ceil((hours * 3600) / METRIC_SAMPLE_INTERVAL_SECONDS);
}

/**
 * 히스토리 조회 결과와 WebSocket 실시간 포인트를 병합한다.
 *
 * 상한은 **선택 기간에 비례**해야 한다. 고정 360(1시간치)으로 자르면 24시간을
 * 선택해도 첫 실시간 포인트가 도착하는 순간 차트가 최근 1시간으로 무너진다 —
 * 헤더는 "최근 24시간"이라 쓰면서 실제로는 1시간만 그리는 오판 유도 상태였다.
 * 초과분은 오래된 쪽부터 버려 선택 기간의 최신 창을 보존한다.
 *
 * timestamp 문자열 비교로 중복만 제거하고 시간 파싱은 하지 않는다 — 백엔드
 * timestamp는 zone 표기 없는 UTC 문자열이라 naive Date 파싱은 로컬 zone에서
 * 어긋난다.
 */
export function mergeChartData(
  history: MetricHistoryPoint[],
  live: MetricHistoryPoint[],
  chartHours: number,
): MetricHistoryPoint[] {
  if (live.length === 0) return history;

  const merged = [...history];
  const seen = new Set(history.map((point) => point.timestamp));
  for (const point of live) {
    if (!seen.has(point.timestamp)) {
      merged.push(point);
      seen.add(point.timestamp);
    }
  }

  const cap = maxPointsForWindow(chartHours);
  if (merged.length > cap) {
    return merged.slice(merged.length - cap);
  }
  return merged;
}

export type MetricKind = 'cpu' | 'memory' | 'io';

type MetricSeries = { key: keyof Omit<MetricHistoryPoint, 'timestamp'>; label: string; color: string };

const METRIC_SERIES: Record<MetricKind, MetricSeries[]> = {
  cpu: [{ key: 'cpu_pct', label: 'CPU 사용량', color: 'var(--color-ok)' }],
  memory: [{ key: 'mem_pct', label: '메모리 사용량', color: 'var(--color-brand)' }],
  io: [
    { key: 'io_read', label: 'Disk Read', color: 'var(--color-warn)' },
    { key: 'io_write', label: 'Disk Write', color: 'var(--color-danger)' },
  ],
};

/** `lib/format` `formatBytes`(Common 2진 모드)와 같은 1024 단위·IEC 이름. */
const BYTE_UNITS = ['B', 'KiB', 'MiB', 'GiB', 'TiB'] as const;

export type MetricChartRow = Record<string, string | number | null> & { time: string };

export type MetricChartModel = {
  rows: MetricChartRow[];
  series: { key: string; label: string; color: string }[];
  /** 값 뒤 단위. 툴팁은 숫자만 보이므로 계열 이름에도 붙인다. */
  unit: string;
};

/**
 * Common 선 차트(`EChartsLineChart`)용 행을 만든다.
 *
 * Common 툴팁은 축 값과 숫자를 원문 그대로 보여 준다(정밀도 보존). 그래서 표시용
 * 변환을 여기서 끝낸다 — X축 값은 이미 포맷한 KST 시각 문자열, 값은 소수 한두 자리로
 * 반올림한다. I/O 바이트는 창 안 최댓값 기준으로 2진 단위 하나를 골라 나눈다
 * (`formatBytes`와 같은 1024 단위·IEC 이름). 시각 변환에 실패한 점은 원문 시각을 그대로 둔다.
 */
export function buildMetricChartModel(
  points: MetricHistoryPoint[],
  kind: MetricKind,
  formatTime: (timestamp: string) => string,
): MetricChartModel {
  const series = METRIC_SERIES[kind];
  let unit = '%';
  let divisor = 1;
  if (kind === 'io') {
    const max = points.reduce(
      (acc, point) => Math.max(acc, ...series.map(({ key }) => (Number.isFinite(point[key]) ? point[key] : 0))),
      0,
    );
    let index = 0;
    while (max / divisor >= 1024 && index < BYTE_UNITS.length - 1) {
      divisor *= 1024;
      index += 1;
    }
    unit = BYTE_UNITS[index];
  }
  const rows = points.map((point) => {
    const row: MetricChartRow = { time: formatTime(point.timestamp) };
    for (const { key } of series) {
      const value = point[key];
      row[key] = Number.isFinite(value) ? Number((value / divisor).toPrecision(3)) : null;
    }
    return row;
  });
  return {
    rows,
    series: series.map(({ key, label, color }) => ({ key, label: `${label} (${unit})`, color })),
    unit,
  };
}

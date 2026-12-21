'use client';

import { memo, useMemo } from 'react';
import { ChartRowTimeSelector } from '@kor-travel/ui/chart-time-selector';
import { EChartsLineChart, type ChartConfig } from '@kor-travel/ui/echarts-line-chart';

import { buildMetricChartModel, type MetricKind } from '@/lib/chartData';
import type { MetricHistoryPoint } from '@/lib/containerPresentation';
import { formatTimestamp } from '@/lib/format';

/** 컨테이너 성능 이력 선 차트. 그리기·툴팁·범례는 Common `EChartsLineChart`가 맡는다.
 * 대시보드의 다른 갱신(WS 상태 등)으로 다시 그려질 때 옵션·색 해석을 되풀이하지 않도록
 * 입력이 바뀔 때만 모델·설정을 만든다(memo + useMemo). */
function MetricChart({
  points,
  kind,
  includeDate,
}: {
  points: MetricHistoryPoint[];
  kind: MetricKind;
  includeDate: boolean;
}) {
  const model = useMemo(
    () => buildMetricChartModel(points, kind, (timestamp) => formatTimestamp(timestamp, { includeDate })),
    [points, kind, includeDate],
  );
  const config = useMemo<ChartConfig>(
    () => Object.fromEntries(
      model.series.map(({ key, label, color }) => [key, { label, colors: { light: [color], dark: [color] } }]),
    ),
    [model.series],
  );
  const unit = model.unit;
  const formatTick = useMemo(() => (value: number) => `${value}${unit === '%' ? '%' : ` ${unit}`}`, [unit]);
  return (
    <>
      <div className="h-[300px] mt-6 w-full shrink-0 bg-subtle border border-line rounded-card p-4">
        <EChartsLineChart
          animation={false}
          className="h-full w-full"
          config={config}
          curveType="monotone"
          data={model.rows}
          xDataKey="time"
        >
          <EChartsLineChart.Grid />
          <EChartsLineChart.XAxis />
          <EChartsLineChart.YAxis tickFormatter={formatTick} />
          <EChartsLineChart.Tooltip />
          <EChartsLineChart.Legend />
          {model.series.map(({ key }) => (
            <EChartsLineChart.Line dataKey={key} key={key} strokeWidth={2} />
          ))}
        </EChartsLineChart>
      </div>
      <ChartRowTimeSelector
        label="성능"
        rows={model.rows}
        timeOf={(_, index) => points[index]?.timestamp ?? null}
        stepButtons
        toggleOnClick
        renderValue={(time, rows) => [
          formatTimestamp(time, { includeDate: true }) + ' KST',
          ...rows.flatMap(row => model.series.map(({ key, label }) => label + '\u00a0' + (row[key] ?? '미제공'))),
        ].join(' · ')}
      />
    </>
  );
}

export default memo(MetricChart);

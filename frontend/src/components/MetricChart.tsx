'use client';

import { EChartsLineChart, type ChartConfig } from '@kor-travel/ui/echarts-line-chart';

import type { MetricChartModel } from '@/lib/chartData';

/** 컨테이너 성능 이력 선 차트. 그리기·툴팁·범례는 Common `EChartsLineChart`가 맡는다. */
export default function MetricChart({ model }: { model: MetricChartModel }) {
  const config: ChartConfig = Object.fromEntries(
    model.series.map(({ key, label, color }) => [key, { label, colors: { light: [color], dark: [color] } }]),
  );
  return (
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
      <EChartsLineChart.YAxis tickFormatter={(value) => `${value}${model.unit === '%' ? '%' : ` ${model.unit}`}`} />
      <EChartsLineChart.Tooltip />
      <EChartsLineChart.Legend />
      {model.series.map(({ key }) => (
        <EChartsLineChart.Line dataKey={key} key={key} strokeWidth={2} />
      ))}
    </EChartsLineChart>
  );
}

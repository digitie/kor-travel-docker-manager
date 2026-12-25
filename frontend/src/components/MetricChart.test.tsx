// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import MetricChart from './MetricChart';

vi.mock('@kor-travel/ui/echarts-line-chart', () => {
  const slot = () => null;
  return { EChartsLineChart: Object.assign(slot, {
    Grid: slot, XAxis: slot, YAxis: slot, Tooltip: slot, Legend: slot, Line: slot,
  }) };
});

afterEach(cleanup);

it('축 라벨이 같아도 원시 시각으로 선택하고 갱신·결측·단위를 반영한다', () => {
  const points = ['01', '02'].map(day => ({
    timestamp: '2026-11-' + day + 'T00:00:00Z', cpu_pct: 0, mem_pct: 0,
    io_read: 1024, io_write: Number.NaN,
  }));
  const { rerender } = render(<MetricChart points={points} kind="io" includeDate={false} />);
  const button = screen.getByRole('button', { name: '성능' });
  const status = screen.getByRole('status');
  fireEvent.click(button);
  expect(status.textContent).toContain('11/02 09:00:00 KST');
  expect(status.textContent).toMatch(/Disk Read .*KiB.*1.*Disk Write .*미제공/);
  fireEvent.keyDown(button, { key: 'Home' });
  expect(status.textContent).toContain('11/01');
  rerender(<MetricChart points={points.map(p => ({ ...p, io_read: 2048 }))} kind="io" includeDate />);
  expect(status.textContent).toMatch(/11\/01.*KiB.*2/);
  expect(fireEvent.keyDown(button, { key: 'Escape' })).toBe(true);
  rerender(<MetricChart points={points.slice(1)} kind="io" includeDate />);
  expect(status.textContent).toBe('');
});

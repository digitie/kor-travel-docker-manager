import { describe, expect, it } from 'vitest';

import { formatBytes, formatTimestamp } from './format';

// 시각은 실행 환경 TZ와 무관하게 항상 KST(Common formatKst)로 표기한다.

describe('formatTimestamp', () => {
  it('zone 없는 UTC를 KST로 변환한다 (GM-02 후속: 9시간 어긋남 회귀)', () => {
    expect(formatTimestamp('2026-09-01 03:30:00')).toBe('12:30:00');
  });

  it('includeDate면 MM/DD를 붙인다 (24h·72h 창의 반복 라벨 방지)', () => {
    expect(formatTimestamp('2026-09-01 03:30:00', { includeDate: true })).toBe('09/01 12:30:00');
  });

  it('자정 근처 UTC는 날짜가 넘어간다 (KST +9)', () => {
    expect(formatTimestamp('2026-09-01 20:00:00', { includeDate: true })).toBe('09/02 05:00:00');
  });

  it('파싱 불가 입력은 원문을 그대로 반환한다', () => {
    expect(formatTimestamp('not-a-date')).toBe('not-a-date');
  });

  it('빈 문자열은 빈 문자열', () => {
    expect(formatTimestamp('')).toBe('');
  });

  it('이미 zone이 있는 ISO 입력에 Z를 중복하지 않는다', () => {
    expect(formatTimestamp('2026-09-01T03:30:00Z')).toBe('12:30:00');
    expect(formatTimestamp('2026-09-01T12:30:00+09:00')).toBe('12:30:00');
  });
});

describe('formatBytes', () => {
  it('0과 undefined는 0 B', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(undefined)).toBe('0 B');
  });

  it('단위 경계', () => {
    expect(formatBytes(1024)).toBe('1 KB');
    expect(formatBytes(1024 * 1024)).toBe('1 MB');
  });
});

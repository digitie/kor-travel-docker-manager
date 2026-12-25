import { describe, expect, it } from 'vitest';

import { formatBytes, formatTimestamp } from './format';

// 시각은 실행 환경 TZ와 무관하게 항상 KST(Common formatKst)로 표기한다.

describe('formatTimestamp', () => {
  it('UTC 표시가 있는 시각을 KST로 변환한다 (GM-02 후속: 9시간 어긋남 회귀)', () => {
    expect(formatTimestamp('2026-09-01T03:30:00Z')).toBe('12:30:00');
  });

  it('includeDate면 MM/DD를 붙인다 (24h·72h 창의 반복 라벨 방지)', () => {
    expect(formatTimestamp('2026-09-01T03:30:00Z', { includeDate: true })).toBe('09/01 12:30:00');
  });

  it('자정 근처 UTC는 날짜가 넘어간다 (KST +9)', () => {
    expect(formatTimestamp('2026-09-01T20:00:00Z', { includeDate: true })).toBe('09/02 05:00:00');
  });

  it('파싱 불가 입력은 원문을 그대로 반환한다', () => {
    expect(formatTimestamp('not-a-date')).toBe('not-a-date');
    // 시간대 표시가 없으면 9시간 어긋난 시각 대신 원문을 보인다.
    expect(formatTimestamp('2026-09-01T03:30:00')).toBe('2026-09-01T03:30:00');
  });

  it('빈 문자열은 빈 문자열', () => {
    expect(formatTimestamp('')).toBe('');
  });

  it('다른 시간대 표시도 그대로 읽는다', () => {
    expect(formatTimestamp('2026-09-01T12:30:00+09:00')).toBe('12:30:00');
  });
});

describe('formatBytes', () => {
  it('0은 0 B, 값이 없으면 —', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(undefined)).toBe('—');
    expect(formatBytes(null)).toBe('—');
  });

  it('2진(1024) 단위와 IEC 이름', () => {
    expect(formatBytes(1023)).toBe('1,023 B');
    expect(formatBytes(1024)).toBe('1.0 KiB');
    expect(formatBytes(1024 * 1024)).toBe('1.0 MiB');
    expect(formatBytes(512 * 1024 * 1024)).toBe('512.0 MiB');
    // 반올림해 다음 단위에 닿으면 올린다.
    expect(formatBytes(1024 * 1024 - 1)).toBe('1.0 MiB');
  });
});

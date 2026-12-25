import { describe, expect, it } from 'vitest';
import { ContainerStatus, getStatusConfig, statusLabel, visibleLocalContainers } from './containerPresentation';

const item = (id: string, status: string, extra: Partial<ContainerStatus> = {}): ContainerStatus =>
  ({ id, name: id, status, state: status, ports: [], ...extra });

describe('로컬 실행 원장', () => {
  const rows = [item('api', 'running'), item('old', 'exited'), item('never', 'not_created'),
    item('other-host', 'up', { remote: true }), item('unknown', 'running', { observed_only: true }),
    item('retrying', 'restarting'), item('unavailable', 'offline')];

  it('기본 목록은 실행 중·재시작 중이며 미등록 실행 컨테이너도 포함한다', () => {
    expect(visibleLocalContainers(rows).map((row) => row.id)).toEqual(['api', 'unknown', 'retrying']);
  });
  it('중지 항목 포함에도 미생성·다른 호스트·연결 불가 선언은 제외한다', () => {
    expect(visibleLocalContainers(rows, true).map((row) => row.id)).toEqual(['api', 'old', 'unknown', 'retrying']);
  });
});

describe('다른 서버의 상태', () => {
  it('로그인 필요는 정상으로, 접근 거부는 주의로, 접속 거절은 두 가지 원인을 함께 보인다', () => {
    expect(statusLabel('auth')).toBe('원격 응답 정상(로그인 필요)');
    expect(getStatusConfig('auth')).toEqual(getStatusConfig('up'));
    expect(statusLabel('denied')).toBe('원격 접근 거부(상태 주소의 접근 규칙 확인)');
    expect(getStatusConfig('denied').textClass).toContain('text-warn');
    expect(statusLabel('refused')).toBe('원격 접속 거절(앱이 멈췄거나 접속이 제한됨)');
    expect(getStatusConfig('refused')).toEqual(getStatusConfig('down'));
    expect(getStatusConfig('error')).toEqual(getStatusConfig('down'));
  });
});

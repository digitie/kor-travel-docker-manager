import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWithQueryClient } from '@/test-utils';
import { ApiError, apiJson, postJson, type BackupJob } from '@/lib/api';
import BackupHistoryPanel from './BackupHistoryPanel';

vi.mock('@/lib/api', async (original) => ({ ...await original<typeof import('@/lib/api')>(), apiJson: vi.fn(), postJson: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });
it('승인 뒤 서버가 반환한 진행 작업을 캐시에 연결하고 완료로 표시하지 않는다', async () => {
  const job: BackupJob = { job_id: 'new-job', kind: 'db_backup_create', key: 'geo', state: 'running',
    started_at_unix: Date.now() / 1000, finished_at_unix: null, result: null, error: null };
  vi.mocked(apiJson).mockImplementation(async (path) => {
    if (path.includes('/offbox-sync-status')) return { configured: false, status: null } as never;
    if (path.includes('/backup-engine/')) return { roles: ['geo', 'pinvi'], backups: [] } as never;
    if (path.endsWith('/jobs/new-job')) return new Promise(() => {});
    if (path.endsWith('/jobs')) return { job: null } as never;
    return { roles: ['geo'], backups: [] } as never;
  });
  let accept!: (value: BackupJob) => void;
  vi.mocked(postJson).mockReturnValue(new Promise((resolve) => { accept = resolve as typeof accept; }));
  const { queryClient } = renderWithQueryClient(<BackupHistoryPanel onClose={() => {}} />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole('button', { name: 'geo' }));
  const create = screen.getByRole('button', { name: '백업 생성' });
  await waitFor(() => expect(create).toBeEnabled()); await user.click(create);
  expect(postJson).not.toHaveBeenCalled();
  const start = await screen.findByRole('button', { name: '백업 시작' });
  fireEvent.click(start);
  fireEvent.click(start);
  // 응답이 오기 전에 다시 누르거나 Enter를 쳐도 한 번만 보내고, 초점은 단추에 남는다.
  await waitFor(() => expect(create).toHaveAttribute('aria-disabled', 'true'));
  create.focus();
  await user.keyboard('{Enter} ');
  await user.click(create);
  expect(create).toHaveFocus();
  expect(postJson).toHaveBeenCalledTimes(1);
  accept(job);
  await waitFor(() => expect(queryClient.getQueryData(['backup-job', 'geo', 'new-job'])).toEqual(job));
  expect(screen.getByText(/백업이 진행 중입니다/)).toBeInTheDocument();
  expect(screen.queryByText(/백업이 끝났습니다/)).not.toBeInTheDocument();
});

it('백업 이력을 공용 표로 보이고, 신선도는 역할 필터와 무관한 전체 목록으로, 읽지 못한 기록은 상태 칸과 요약 한 줄로 보인다', async () => {
  const now = Date.now() / 1000;
  const geo = { role: 'geo', created_at_unix: now - 3600, duration_sec: 1, sha256: 'a'.repeat(64), byte_size: 2048,
    backup_filename: 'geo-1.dump', instance: 'shared', db_size_bytes: 1, toc_entry_count: 1, alembic_head: 'rev1' };
  const pinviOld = { ...geo, role: 'pinvi', created_at_unix: now - 72 * 3600, backup_filename: 'pinvi-old.dump' };
  const forestOld = { ...geo, role: 'forest', created_at_unix: now - 90 * 24 * 3600, backup_filename: 'forest-old.dump' };
  const broken = { state: 'unreadable', filename: 'broken.json', reason: 'manifest json invalid' };
  vi.mocked(apiJson).mockImplementation(async (path) => {
    if (path.includes('/offbox-sync-status')) return { configured: false, status: null } as never;
    if (path.includes('/backup-engine/')) return { roles: ['geo', 'pinvi'], backups: [] } as never;
    if (path.endsWith('/jobs')) return { job: null } as never;
    if (path.includes('role=geo')) return { roles: ['geo', 'pinvi'], backups: [geo] } as never;
    return { roles: ['geo', 'pinvi', 'forest'], backups: [geo, pinviOld, forestOld, broken] } as never;
  });
  renderWithQueryClient(<BackupHistoryPanel onClose={() => {}} />);
  expect(screen.getByRole('button', { name: 'DB 백업 닫기' })).toBeVisible();
  const table = await screen.findByRole('table', { name: '백업 이력' });
  await waitFor(() => expect(table).toHaveTextContent('geo-1.dump'));
  expect(table).toHaveTextContent('2.0 KiB');
  expect(table).toHaveTextContent('rev1');
  expect(table).toHaveTextContent('기록됨');
  expect(table).toHaveTextContent('broken.json');
  expect(screen.getByRole('alert')).toHaveTextContent('읽을 수 없는 백업 기록이 1개');
  // 기대 주기(geo 없음, pinvi 24시간)가 있는 역할만, 역할 필터와 무관한 전체 목록으로 판정한다. pinvi는 72시간 전이라 오래됨.
  const freshness = await screen.findByRole('list', { name: '역할별 마지막 백업' });
  expect(freshness.querySelector('[data-role="pinvi"]')).toHaveAttribute('data-stale', 'true');
  expect(freshness.querySelector('[data-role="geo"]')).toBeNull();
  // forest는 손으로만 뜨므로 오래돼도 경고하지 않는다.
  expect(freshness.querySelector('[data-role="forest"]')).toBeNull();
});

it('백업 이력과 엔진 백업을 읽지 못하면 오류와 요청 번호를 보인다', async () => {
  vi.mocked(apiJson).mockImplementation(async (path) => {
    if (path.includes('/offbox-sync-status')) return { configured: false, status: null } as never;
    if (path.includes('/backup-engine/')) throw new ApiError(503, JSON.stringify({ detail: '엔진 응답 없음' }), 'req-engine-1');
    if (path.endsWith('/jobs')) return { job: null } as never;
    throw new ApiError(500, JSON.stringify({ detail: '목록 읽기 실패' }), 'req-history-1');
  });
  renderWithQueryClient(<BackupHistoryPanel onClose={() => {}} />);
  await waitFor(() => expect(screen.getByRole('table', { name: '백업 이력' })).toHaveTextContent('목록 읽기 실패'));
  expect(screen.getByText('req-history-1')).toBeVisible();
  await waitFor(() => expect(screen.getByRole('table', { name: '엔진 백업' })).toHaveTextContent('엔진 응답 없음'));
  expect(screen.getByText('req-engine-1')).toBeVisible();
});

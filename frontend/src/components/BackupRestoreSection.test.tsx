import { parseAdminIdentity } from '@kor-travel/ui/admin-identity';
import { afterEach, expect, it, vi } from 'vitest';
import { fireEvent, cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { BackupRecord, RestorePlan, RestoreRun } from '@kor-travel/ui/backup-restore-model';
import { renderWithQueryClient } from '@/test-utils';
import { ApiError, apiJson, postJson } from '@/lib/api';
import BackupRestoreSection from './BackupRestoreSection';

vi.mock('@/lib/api', async (original) => ({ ...await original<typeof import('@/lib/api')>(), apiJson: vi.fn(), postJson: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

const BACKUP_ID = '20261217T030000Z-1a2b3c4d';

function record(over: Partial<BackupRecord> = {}): BackupRecord {
  return {
    role: 'map_application', backup_id: BACKUP_ID, state: 'available', reason: null, pinned: false,
    created_at: '2026-12-17T03:00:00Z', database: 'kor_travel_map', size_bytes: 4096, sha256: 'a'.repeat(64),
    schema_revision: 'rev1', server_version: '18.1', source_instance: 'kor-travel-shared-postgres',
    retention: 'default', labels: {}, schema_version: 2, dump_format: 'directory', file_count: 3, ...over,
  };
}

const PLAN: RestorePlan = {
  run_id: '20261218T040000Z-00aa11bb', backup_id: BACKUP_ID, database: 'kor_travel_map',
  staging: 'kor_travel_map__rs_00aa11bb', previous: 'kor_travel_map__prev_20261218040000',
  confirm_phrase: `RESTORE kor_travel_map FROM ${BACKUP_ID}`, plan_digest: 'd'.repeat(64),
  findings: [], steps: ['preflight', 'restoring', 'carrying', 'validating', 'draining', 'switching', 'verifying', 'done'],
  notes: ['복원 동안 멈추는 컨테이너: kor-travel-map-api'], can_run: true, current_oid: 1, dump_sha256: 'a'.repeat(64),
  manifest_version: 2, dump_format: 'directory', dump_file_count: 3, restore_jobs: 4,
};

const DONE_RUN: RestoreRun = {
  run_id: PLAN.run_id, kind: 'restore_swap', role: 'map_application', backup_id: BACKUP_ID,
  database: { name: 'kor_travel_map', oid: 2 }, state: 'done',
  phases: PLAN.steps.map((name) => ({ name, status: 'done', started_at: null, finished_at: null, code: null, message: '' })),
  executor: 'admin', requester: null, reason: '장애 복구 시험', started_at: '2026-12-18T04:00:00Z', finished_at: '2026-12-18T04:10:00Z',
};

function mockEngine(rows: BackupRecord[] = [record()]) {
  vi.mocked(apiJson).mockImplementation(async (path: string) => {
    if (path.includes('/legacy-candidates')) return { items: [] } as never;
    if (path.endsWith('/plan')) return PLAN as never;
    if (path.includes('/runs/')) return DONE_RUN as never;
    if (path.includes('/backup-engine/backups')) return { roles: ['map_application'], backups: rows } as never;
    throw new Error(`unexpected ${path}`);
  });
}

it('조회 권한만 있으면 형식 열과 행은 보이고 동작 버튼은 없다', async () => {
  mockEngine([record(), record({ backup_id: '20261216T030000Z-00000001', schema_version: 2, dump_format: 'custom', file_count: 1 })]);
  renderWithQueryClient(<BackupRestoreSection role="all" roles={parseAdminIdentity({ roles: ['viewer'] })} confirm={vi.fn()} />);
  const table = await screen.findByRole('table', { name: '엔진 백업' });
  await waitFor(() => expect(table).toHaveTextContent('directory · 파일 3개'));
  expect(table).toHaveTextContent('custom');
  expect(within(table).queryByRole('button', { name: /복원/ })).toBeNull();
});

it('운영자는 복원 검증만, 패널 확인 뒤 drill을 시작한다', async () => {
  mockEngine();
  vi.mocked(postJson).mockResolvedValue({ job_id: 'drill-1', kind: 'db_restore_drill', key: 'map_application', state: 'running',
    started_at_unix: 1, finished_at_unix: null, result: null, error: null } as never);
  const confirm = vi.fn(async () => true);
  renderWithQueryClient(<BackupRestoreSection role="map_application" roles={parseAdminIdentity({ roles: ['viewer', 'operator'] })} confirm={confirm} />);
  const user = userEvent.setup();
  const table = await screen.findByRole('table', { name: '엔진 백업' });
  await waitFor(() => expect(within(table).getByRole('button', { name: `${BACKUP_ID} 복원 검증` })).toBeInTheDocument());
  expect(within(table).queryByRole('button', { name: `${BACKUP_ID}로 복원 교체` })).toBeNull();
  const drill = within(table).getByRole('button', { name: `${BACKUP_ID} 복원 검증` });
  fireEvent.click(drill);
  fireEvent.click(drill);
  expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ confirmLabel: '복원 검증' }));
  await waitFor(() => expect(postJson).toHaveBeenCalledWith(
    `/api/v1/backup-engine/map_application/backups/${BACKUP_ID}/drill`, {}));
  expect(postJson).toHaveBeenCalledTimes(1);
  expect(await screen.findByText(`map_application · ${BACKUP_ID}`)).toBeInTheDocument();
  await waitFor(() => expect(apiJson).toHaveBeenCalledWith('/api/v1/backup-engine/map_application/drills/drill-1'));
  expect(await screen.findByRole('alert')).toBeInTheDocument();
});

it('관리자 복원: 위험 표시 버튼 → 패널 확인 → 계획·사유·정확 문구 → 실행 → 진행 조회', async () => {
  mockEngine();
  vi.mocked(postJson).mockResolvedValue({ run_id: PLAN.run_id, job_id: 'job-1' } as never);
  const confirm = vi.fn(async () => true);
  renderWithQueryClient(<BackupRestoreSection role="map_application" roles={parseAdminIdentity({ roles: ['viewer', 'operator', 'admin'] })} confirm={confirm} />);
  const user = userEvent.setup();
  const table = await screen.findByRole('table', { name: '엔진 백업' });
  const restore = await within(table).findByRole('button', { name: `${BACKUP_ID}로 복원 교체` });
  expect(restore).toHaveAttribute('data-dangerous', 'true');
  await user.click(restore);
  expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ destructive: true, confirmLabel: '복원 계획 열기' }));
  const dialog = await screen.findByRole('dialog', { name: 'map_application 복원 교체' });
  await waitFor(() => expect(dialog.querySelector('[data-slot="restore-plan-dump"]'))
    .toHaveTextContent('directory · 파일 3개 · 병렬 복원 4 · manifest v2'));
  expect(dialog).toHaveTextContent('복원 동안 멈추는 컨테이너: kor-travel-map-api');
  const run = within(dialog).getByRole('button', { name: '복원 교체 실행' });
  expect(run).toBeDisabled();
  await user.type(within(dialog).getByLabelText(/사유/), '장애 복구 시험');
  await user.type(within(dialog).getByLabelText(/확인 문구|문구/), PLAN.confirm_phrase);
  await waitFor(() => expect(run).toBeEnabled());
  // 다시 그리기 전의 두 번째 누름과 Enter에도 복원은 한 번만 보낸다.
  fireEvent.click(run);
  fireEvent.click(run);
  await user.keyboard('{Enter}');
  await waitFor(() => expect(postJson).toHaveBeenCalledWith('/api/v1/backup-engine/map_application/restore', {
    backup_id: BACKUP_ID, run_id: PLAN.run_id, plan_digest: PLAN.plan_digest, confirm: PLAN.confirm_phrase, reason: '장애 복구 시험',
  }));
  expect(postJson).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(apiJson).toHaveBeenCalledWith(`/api/v1/backup-engine/map_application/runs/${PLAN.run_id}`));
  await waitFor(() => expect(dialog.querySelector('[data-slot="restore-result"]')).toHaveAttribute('data-state', 'done'));
});

it('서버가 실행을 거절하면(409 PLAN_BLOCKED) 진행으로 넘어가지 않고 계획 다시 조회를 안내한다', async () => {
  mockEngine();
  vi.mocked(postJson).mockRejectedValue(new ApiError(409, JSON.stringify({ detail: { code: 'PLAN_BLOCKED', message: 'WRITERS_UNCONFIGURED' } }), 'req-restore-1'));
  renderWithQueryClient(<BackupRestoreSection role="map_application" roles={parseAdminIdentity({ roles: ['admin'] })} confirm={vi.fn(async () => true)} />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole('button', { name: `${BACKUP_ID}로 복원 교체` }));
  const dialog = await screen.findByRole('dialog', { name: 'map_application 복원 교체' });
  const run = await within(dialog).findByRole('button', { name: '복원 교체 실행' });
  await user.type(within(dialog).getByLabelText(/사유/), '장애 복구 시험');
  await user.type(within(dialog).getByLabelText(/확인 문구|문구/), PLAN.confirm_phrase);
  await user.click(run);
  await waitFor(() => expect(dialog).toHaveTextContent('실행 요청이 거부되었습니다(PLAN_BLOCKED)'));
  expect(dialog).toHaveTextContent('지금은 이 백업으로 복원할 수 없습니다.');
  expect(dialog).not.toHaveTextContent('WRITERS_UNCONFIGURED');
  expect(within(dialog).getByText('req-restore-1')).toBeInTheDocument();
  expect(apiJson).not.toHaveBeenCalledWith(expect.stringContaining('/runs/'));
});

it('패널 확인을 취소하면 복원 대화를 열지 않고, 읽지 못한 행에는 동작이 없다', async () => {
  mockEngine([record(), record({ backup_id: '20261215T030000Z-00000002', state: 'unreadable', reason: 'MANIFEST_UNSUPPORTED' })]);
  renderWithQueryClient(<BackupRestoreSection role="all" roles={parseAdminIdentity({ roles: ['admin'] })} confirm={vi.fn(async () => false)} />);
  const user = userEvent.setup();
  const table = await screen.findByRole('table', { name: '엔진 백업' });
  await waitFor(() => expect(table).toHaveTextContent('MANIFEST_UNSUPPORTED'));
  expect(within(table).queryByRole('button', { name: '20261215T030000Z-00000002로 복원 교체' })).toBeNull();
  await user.click(within(table).getByRole('button', { name: `${BACKUP_ID}로 복원 교체` }));
  expect(screen.queryByRole('dialog')).toBeNull();
});

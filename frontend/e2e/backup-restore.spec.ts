import { test, expect, type Page } from '@playwright/test';
import { login, mockBackend, openMenu } from './mock-backend';

// Common 복원 대화(@kor-travel/ui/backup-restore)를 Manager 백업 이력에서 연다. 합성 백엔드만 쓰고 운영 DB·Docker는
// 호출하지 않는다. 서버가 문구·token·권한을 다시 판정하므로 여기서는 UI 계약(위험 표시·패널 확인·정확 문구·
// 진행 조회·거절 처리)만 본다.
const BACKUP_ID = '20261217T030000Z-1a2b3c4d';
const RUN_ID = '20261218T040000Z-00aa11bb';
const STEPS = ['preflight', 'restoring', 'carrying', 'validating', 'draining', 'switching', 'verifying', 'done'];

const engineRow = (over: Record<string, unknown> = {}) => ({
  role: 'geo', backup_id: BACKUP_ID, state: 'available', reason: null, pinned: false, created_at: '2026-12-17T03:00:00Z',
  database: 'kor_travel_geo', size_bytes: 4096, sha256: 'a'.repeat(64), schema_revision: 'rev1', server_version: '18.1',
  source_instance: 'kor-travel-shared-postgres', retention: 'default', labels: {}, schema_version: 2,
  dump_format: 'directory', file_count: 3, ...over,
});

const plan = {
  run_id: RUN_ID, backup_id: BACKUP_ID, database: 'kor_travel_geo', staging: 'kor_travel_geo__rs_00aa11bb',
  previous: 'kor_travel_geo__prev_20261218040000', confirm_phrase: `RESTORE kor_travel_geo FROM ${BACKUP_ID}`,
  plan_digest: 'd'.repeat(64), findings: [{ code: 'SCHEMA_REVISION_DIFFERS', blocking: false, message: '복원 뒤 migration' }],
  steps: STEPS, notes: ['복원 동안 멈추는 컨테이너: kor-travel-geo-api'], can_run: true, current_oid: 1,
  dump_sha256: 'a'.repeat(64), manifest_version: 2, dump_format: 'directory', dump_file_count: 3, restore_jobs: 4,
};

const doneRun = {
  run_id: RUN_ID, kind: 'restore_swap', role: 'geo', backup_id: BACKUP_ID, database: { name: 'kor_travel_geo', oid: 2 },
  state: 'done', phases: STEPS.map((name) => ({ name, status: 'done', started_at: null, finished_at: null, code: null, message: '' })),
  executor: 'admin', requester: null, reason: '장애 복구 시험', started_at: '2026-12-18T04:00:00Z', finished_at: '2026-12-18T04:10:00Z',
};

async function openBackups(page: Page) {
  const menu = await openMenu(page);
  await menu.getByRole('button', { name: '백업 이력', exact: true }).click();
  const dialog = page.getByRole('dialog').filter({ has: page.getByRole('table', { name: '엔진 백업' }) });
  await expect(dialog).toBeVisible();
  return dialog;
}

test('백업 이력: 엔진 백업 형식 열과 관리자 복원 교체(계획 → 사유·문구 → 진행)', async ({ page }, testInfo) => {
  const backend = await mockBackend(page, testInfo, { backupEngine: {
    backups: [engineRow(), engineRow({ backup_id: '20261216T030000Z-00000001', schema_version: 2, dump_format: 'custom', file_count: 1 })],
    plan, run: doneRun } });
  await login(page);
  const panel = await openBackups(page);
  const table = panel.getByRole('table', { name: '엔진 백업' });
  await expect(table).toContainText('directory · 파일 3개');
  await expect(table).toContainText('custom');

  const restore = table.getByRole('button', { name: `${BACKUP_ID}로 복원 교체` });
  await expect(restore).toHaveAttribute('data-dangerous', 'true');
  await restore.click();
  // Manager 패널 확인(usePanelConfirm) — 파괴적 동작 표시.
  const confirm = page.getByRole('alertdialog');
  await expect(confirm).toContainText('계획을 열까요');
  await confirm.getByRole('button', { name: '복원 계획 열기' }).click();

  const dialog = page.getByRole('dialog', { name: 'geo 복원 교체' });
  await expect(dialog.locator('[data-slot="restore-plan-dump"]')).toHaveText('directory · 파일 3개 · 병렬 복원 4 · manifest v2');
  await expect(dialog).toContainText('kor-travel-geo-api');
  const run = dialog.getByRole('button', { name: '복원 교체 실행' });
  await expect(run).toBeDisabled();
  await dialog.getByLabel(/^사유/).fill('장애 복구 시험');
  await dialog.getByLabel('확인 문구').fill(`RESTORE kor_travel_geo FROM ${BACKUP_ID}x`);
  await expect(run).toBeDisabled();
  await dialog.getByLabel('확인 문구').fill(plan.confirm_phrase);
  await expect(run).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath('restore-confirm.png') });
  await run.click();
  await expect(dialog.locator('[data-slot="restore-result"]')).toHaveAttribute('data-state', 'done');
  expect(backend.restoreRequests()).toEqual([{ backup_id: BACKUP_ID, run_id: RUN_ID, plan_digest: plan.plan_digest,
    confirm: plan.confirm_phrase, reason: '장애 복구 시험' }]);
  expect(backend.errors).toEqual([]);
});

test('백업 이력: 조회 권한에는 복원·검증 버튼이 없다', async ({ page }, testInfo) => {
  const viewer = await mockBackend(page, testInfo, { roles: ['viewer'], backupEngine: { backups: [engineRow()], plan, run: doneRun } });
  await login(page);
  const panel = await openBackups(page);
  await expect(panel.getByRole('table', { name: '엔진 백업' })).toContainText(BACKUP_ID);
  await expect(panel.getByRole('button', { name: /복원 교체$/ })).toHaveCount(0);
  await expect(panel.getByRole('button', { name: /복원 검증$/ })).toHaveCount(0);
  expect(viewer.errors).toEqual([]);
});

test('백업 이력: 서버가 실행을 거절하면(409) 진행으로 넘어가지 않는다', async ({ page }, testInfo) => {
  const admin = await mockBackend(page, testInfo, { backupEngine: { backups: [engineRow()], plan, run: doneRun,
    restoreStatus: 409, restoreBody: { detail: { code: 'PLAN_BLOCKED', message: 'WRITERS_UNCONFIGURED' } } } });
  await login(page);
  const panel = await openBackups(page);
  await panel.getByRole('button', { name: `${BACKUP_ID}로 복원 교체` }).click();
  await page.getByRole('alertdialog').getByRole('button', { name: '복원 계획 열기' }).click();
  const dialog = page.getByRole('dialog', { name: 'geo 복원 교체' });
  await dialog.getByLabel(/^사유/).fill('장애 복구 시험');
  await dialog.getByLabel('확인 문구').fill(plan.confirm_phrase);
  await dialog.getByRole('button', { name: '복원 교체 실행' }).click();
  await expect(dialog.getByRole('alert')).toContainText('실행 요청이 거부되었습니다(PLAN_BLOCKED)');
  await expect(dialog).toContainText('지금은 이 백업으로 복원할 수 없습니다.');
  await expect(dialog).not.toContainText('WRITERS_UNCONFIGURED');
  await expect(dialog).toHaveAttribute('data-step', 'confirm');
  expect(admin.restoreRequests()).toHaveLength(1);
  expect(admin.errors).toEqual([]);
});

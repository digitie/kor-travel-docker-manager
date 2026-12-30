import { expect, type Page, type TestInfo } from '@playwright/test';

// 운영 Docker·인증 서버를 호출하지 않는 합성 백엔드. 격리 서버의 정적 파일만 실제로 읽는다.
export const demoContainer = { id: 'demo', name: 'demo-service', display_name: '검증 서비스', role: 'api',
  status: 'running', state: 'running', ports: ['12990:9000'],
  config: { ports: ['12990:9000', '12991:9001'], volumes: [], networks: ['default'], env: {} } };

export type MockBackend = { actions: () => number; errors: string[]; restoreRequests: () => unknown[] };

/** 백업 엔진 응답(엔진 백업 · 복원 영역). 시험이 `backupEngine`으로 바꿔 끼운다. 기본은 빈 목록이다. */
export type MockBackupEngine = { backups: unknown[]; plan?: unknown; run?: unknown; restoreStatus?: number; restoreBody?: unknown };

/** 경보 없는 수집 감시 응답(대시보드 본문의 수집 경보 패널). 시험이 `planeAlerts`로 바꿔 끼운다. */
export const quietPlaneAlerts = {
  schema: 'kor-travel-docker-manager.plane-alerts.v1', host: 'test-host', plane_expected: true, enabled: true,
  config_error: null, interval_seconds: 120, evaluated_at: '2026-11-24T00:00:00Z', evaluation_age_seconds: 30,
  stale: false, evaluation_error: null,
  summary: { state: 'ok', text: '경보가 없습니다.', critical: 0, warning: 0 },
  alerts: [], recent_resolved: [], locations: [], dagster_fds: [], diagnostics: [],
  checks: [{ rule: 'location_tick_stall', label: 'location tick 정지', state: 'ok', detail: '' }],
  notifiers: [{ name: 'webhook', enabled: false, configured: false, url_env: 'KTDM_ALERT_WEBHOOK_URL', last_error: null, last_sent_at: null }],
};

export async function mockBackend(
  page: Page, testInfo: TestInfo, options: { planeAlerts?: unknown; backupEngine?: MockBackupEngine; roles?: string[] } = {},
): Promise<MockBackend> {
  let authenticated = false;
  let actions = 0;
  const restoreRequests: unknown[] = [];
  const engine = options.backupEngine ?? { backups: [] };
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const origin = String(testInfo.project.use.baseURL);
  await page.route('**/*', async (route) => {
    if (new URL(route.request().url()).origin === origin) await route.continue();
    else await route.abort();
  });
  await page.routeWebSocket('**/api/v1/ws/**', () => {});
  await page.route('http://localhost:12901/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    let body: unknown = {};
    // CORS 사전 요청은 세션이나 작업 횟수를 바꾸지 않는다.
    if (route.request().method() === 'POST') {
      if (path.endsWith('/auth/login')) authenticated = true;
      if (path.endsWith('/auth/logout')) {
        authenticated = false;
        body = { ok: true };
      }
      if (path.endsWith('/action')) actions++;
    }
    let status = 200;
    if (path.endsWith('/auth/me')) body = { authenticated, username: 'admin', expires_at: '2099-01-01T00:00:00Z', roles: options.roles ?? ['viewer', 'operator', 'admin'] };
    else if (path.endsWith('/public-api-keys') || path.endsWith('/login-audit-events')) body = [];
    // 엔진 경로를 옛 `/backups`보다 먼저 본다(`/backup-engine/backups`도 `/backups`로 끝난다).
    else if (path.includes('/backup-engine/') && path.endsWith('/restore') && route.request().method() === 'POST') {
      restoreRequests.push(route.request().postDataJSON());
      status = engine.restoreStatus ?? 202;
      body = engine.restoreBody ?? { run_id: (route.request().postDataJSON() as { run_id: string }).run_id, job_id: 'job-1' };
    }
    else if (path.includes('/backup-engine/') && path.endsWith('/plan')) body = engine.plan ?? {};
    else if (path.includes('/backup-engine/') && path.includes('/runs/')) body = engine.run ?? {};
    else if (path.includes('/backup-engine/') && path.endsWith('/legacy-candidates')) body = { items: [] };
    else if (path.endsWith('/backup-engine/backups')) body = { roles: ['geo'], backups: engine.backups };
    else if (path.endsWith('/containers')) body = [demoContainer];
    else if (path.endsWith('/targets')) body = [];
    else if (path.endsWith('/inspect')) body = { ...demoContainer, restart_count: 0, state: { status: 'running', running: true },
      mounts: [{ type: 'bind', source: '/example', destination: '/data', rw: false }] };
    else if (path.endsWith('/backups/offbox-sync-status')) body = { configured: false, status: null };
    else if (path.endsWith('/backups')) body = { roles: ['geo'], backups: [{ role: 'geo', created_at_unix: 1_794_351_600,
      duration_sec: 2, sha256: 'a'.repeat(64), byte_size: 1024, backup_filename: 'demo-backup.dump', instance: 'demo',
      db_size_bytes: 1024, toc_entry_count: 2, alembic_head: null }] };
    else if (path.endsWith('/runtime-pins')) body = { status: 'ok', source: 'test', summary: { state: 'ok', text: '검증 상태', next_action: '' },
      pins: { release_version: 1, pinset_sha256: 'b'.repeat(64), sources: [{ role: 'map', url: 'https://example.com/map.git', revision: 'c'.repeat(40) }],
        rotated_at: '2026-11-11T00:00:00Z', rotated_by: 'tester', reason: '검증' }, lifecycle: { blocked_pinsets: [], history: [] } };
    else if (path.endsWith('/plane-alerts')) body = options.planeAlerts ?? quietPlaneAlerts;
    else if (path.endsWith('/disk-usage')) body = { state: 'unknown', summary: { text: '미확인', detail: '검증용 상태', next_action: '' } };
    else if (path === '/health') body = { status: 'ok' };
    await route.fulfill({ status, json: body, headers: {
      'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Credentials': 'true',
      'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
    } });
  });
  return { actions: () => actions, errors, restoreRequests: () => restoreRequests };
}

export async function login(page: Page) {
  await page.goto('/');
  await page.getByLabel('비밀번호', { exact: true }).fill('example-test-value');
  await page.getByRole('button', { name: '로그인', exact: true }).click();
  await expect(page.getByRole('table', { name: '서비스 원장' })).toContainText('demo-service');
}

/** 좁은 폭에서는 주 메뉴가 drawer 안에 있다. 열린 drawer(dialog)를 돌려준다. */
export async function openMenu(page: Page) {
  const menuButton = page.locator('[data-slot="admin-shell-menu-button"]');
  if (!(await menuButton.isVisible())) return page.locator('[data-slot="admin-shell-rail"]');
  await menuButton.click();
  const drawer = page.getByRole('dialog', { name: '메뉴' });
  await expect(drawer).toBeVisible();
  return drawer;
}

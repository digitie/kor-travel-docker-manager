import { expect, test, type Route } from '@playwright/test';
import { login, mockBackend } from './mock-backend';

// 정상 응답은 기존 mockBackend로 넘긴다. 거절할 POST만 같은 CORS 계약으로 가로챈다.
async function rejectPost(route: Route, status: number, detail: string) {
  await route.fulfill({
    status, json: { detail },
    headers: {
      'Access-Control-Allow-Origin': new URL(route.request().frame().url()).origin,
      'Access-Control-Allow-Credentials': 'true',
    },
  });
}

test('중지 확인 취소 → 처리 중 중복 차단 → 충돌 사유 표시 → 재시작으로 복구', async ({ page }, info) => {
  const backend = await mockBackend(page, info);
  const requests: unknown[] = [];
  let release!: () => void;
  const blocked = new Promise<void>(resolve => { release = resolve; });
  await page.route('http://localhost:12901/api/v1/containers/*/action', async route => {
    const req = route.request();
    if (req.method() !== 'POST') return route.fallback();
    requests.push([new URL(req.url()).pathname, req.postDataJSON()]);
    if (requests.length !== 1) return route.fallback();
    await blocked;
    await rejectPost(route, 409, '다른 작업이 완료될 때까지 중지할 수 없습니다.');
  });
  await login(page);
  const table = page.getByRole('table', { name: '서비스 원장' });
  const stop = table.getByRole('button', { name: '중지', exact: true });
  const restart = table.getByRole('button', { name: '재시작', exact: true });
  const dialog = page.getByRole('alertdialog');
  await stop.click();
  await expect(dialog).toContainText('검증 서비스');
  await page.keyboard.press('Escape');
  await expect(stop).toBeFocused();
  expect(requests).toEqual([]);

  await stop.click();
  const confirm = dialog.getByRole('button', { name: '중지', exact: true });
  try {
    await confirm.press('Enter');
    await expect(dialog).toHaveCount(0);
    await expect(restart).toBeDisabled();
    await page.keyboard.press('Enter');
    await expect.poll(() => requests).toEqual([['/api/v1/containers/demo/action', { action: 'stop' }]]);
    await expect(dialog).toHaveCount(0);
  } finally {
    release();
  }
  const notices = page.getByRole('region', { name: /^알림/ });
  const conflict = notices.getByRole('listitem').filter({ hasText: '다른 작업이 완료될 때까지 중지할 수 없습니다.' });
  await expect(conflict).toBeVisible();
  await conflict.getByRole('button', { name: '닫기', exact: true }).click();
  await expect(conflict).toHaveCount(0);
  await expect(restart).toBeEnabled();
  await restart.click();
  await expect(dialog).toContainText('재시작');
  await dialog.getByRole('button', { name: '재시작', exact: true }).click();
  await expect.poll(backend.actions).toBe(1);
  await expect(stop).toBeEnabled();
  expect(requests).toEqual([
    ['/api/v1/containers/demo/action', { action: 'stop' }],
    ['/api/v1/containers/demo/action', { action: 'restart' }],
  ]);
  expect(backend.errors).toEqual([]);
});

test('빠른 명령의 검색 초기화와 로그아웃 거절 후 세션 재확인·재시도', async ({ page }, info) => {
  const backend = await mockBackend(page, info);
  await login(page);
  const sequence: string[] = [];
  await page.route('http://localhost:12901/api/v1/auth/**', async route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === 'POST' && path.endsWith('/logout')) {
      sequence.push('logout');
      if (sequence.length === 1) return rejectPost(route, 503, '합성 거절 원문');
    } else if (sequence.length && req.method() === 'GET' && path.endsWith('/me')) {
      sequence.push('me');
    }
    await route.fallback();
  });
  const command = page.getByRole('dialog', { name: '빠른 명령' });
  const search = command.getByLabel('명령 검색');
  await page.keyboard.press('Control+k');
  await expect(search).toBeFocused();
  await search.fill('일치하지 않는 명령');
  await expect(command).toContainText('일치하는 명령이 없습니다.');
  await page.keyboard.press('Escape');
  await expect(command).toHaveCount(0);
  expect(sequence).toEqual([]);

  for (const attempt of [1, 2]) {
    await page.getByRole('button', { name: '빠른 명령', exact: true }).first().click();
    await expect(search).toHaveValue('');
    await search.fill('로그아웃');
    await command.getByRole('button', { name: /로그아웃/ }).click();
    await expect(command).toHaveCount(0);
    if (attempt === 1) {
      await expect(page.getByRole('region', { name: /^알림/ })).toContainText('로그아웃하지 못했습니다.');
      await expect(page.locator('body')).not.toContainText('합성 거절 원문');
      await expect(page.getByRole('table', { name: '서비스 원장' })).toContainText('demo-service');
      expect(sequence).toContain('me');
    }
  }
  await expect(page.getByRole('button', { name: '로그인', exact: true })).toBeVisible();
  await expect(page.getByRole('table', { name: '서비스 원장' })).toHaveCount(0);
  expect(sequence.filter(step => step === 'logout')).toHaveLength(2);
  expect(sequence.at(-1)).toBe('me');
  expect(backend.errors).toEqual([]);
});

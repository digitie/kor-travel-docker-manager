import { expect, test } from '@playwright/test';
import { login, mockBackend, openMenu } from './mock-backend';

test('시스템 설정은 독립 주소이며 키보드·뒤로·앞으로·새로고침으로 이동한다', async ({ page }, testInfo) => {
  const backend = await mockBackend(page, testInfo);
  await login(page);
  const settings = (await openMenu(page)).getByRole('link', { name: '설정', exact: true });
  await expect(settings).toHaveAttribute('href', '/settings');
  await settings.press('Enter');
  await expect(page).toHaveURL('/settings');
  const heading = page.getByRole('heading', { name: '인증 및 공개 API 키' });
  await expect(heading).toBeFocused();
  await expect(page).toHaveTitle('Docker Manager - 설정');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(heading).toBeVisible();
  await expect(page.getByRole('button', { name: 'Docker 데몬 점검' })).toBeVisible();
  await expect(page.getByText('저장된 기록이 없습니다.')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('settings.png'), fullPage: true });
  await page.getByLabel('현재 비밀번호', { exact: true }).fill('synthetic-example');
  await page.goBack();
  await expect(page.getByRole('table', { name: '서비스 원장' })).toBeVisible();
  await page.goForward();
  await expect(page.getByLabel('현재 비밀번호', { exact: true })).toHaveValue('');
  await page.reload();
  await expect(heading).toBeVisible();
  const menu = await openMenu(page);
  await expect(menu.getByRole('link', { name: '설정', exact: true })).toHaveAttribute('aria-current', 'page');
  await menu.getByRole('link', { name: '서비스 원장' }).click();
  await expect(page).toHaveURL('/#service-ledger');
  await expect(page.getByRole('table', { name: '서비스 원장' })).toBeVisible();
  await page.keyboard.press('Control+k');
  await page.getByRole('dialog', { name: '빠른 명령' }).getByText('인증 및 공개 API 키').click();
  await expect(heading).toBeVisible();
  await expect(page).toHaveURL('/settings');
  expect(backend.errors).toEqual([]);
});

test('설정 직접 진입은 로그인 후 같은 주소에서 조회자의 목록만 읽는다', async ({ page }, testInfo) => {
  const backend = await mockBackend(page, testInfo, { roles: ['viewer'] });
  const reads: string[] = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/v1/') && !path.startsWith('/api/v1/auth/') && request.method() !== 'OPTIONS') reads.push(path);
  });
  await page.goto('/settings');
  await page.getByLabel('비밀번호', { exact: true }).fill('example-test-value');
  expect(reads).toEqual([]);
  await page.getByRole('button', { name: '로그인', exact: true }).click();
  await expect(page.getByText('발급한 공개 API 키가 없습니다.')).toBeVisible();
  await expect(page.getByLabel('현재 비밀번호')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Docker 데몬 점검' })).toHaveCount(0);
  await expect(page).toHaveURL('/settings');
  expect(reads).toEqual(['/api/v1/admin/public-api-keys']);
  expect(backend.errors).toEqual([]);
});

test('호환 앵커와 응답 미확정 키 발급은 문서 이동 후에도 중복 쓰기를 허용하지 않는다', async ({ page }, testInfo) => {
  const backend = await mockBackend(page, testInfo);
  await login(page);
  let writes = 0;
  await page.route('**/api/v1/admin/public-api-keys', async route => {
    if (route.request().method() !== 'POST') return route.fallback();
    writes++;
    await route.abort('failed');
  });
  await page.goto('/#settings');
  await expect(page).toHaveURL('/settings');
  const create = page.getByRole('button', { name: '랜덤 키 생성' });
  await create.click();
  const confirm = page.getByRole('button', { name: '목록과 감사 기록을 확인했습니다' });
  await expect(confirm).toBeVisible();
  await page.reload();
  await expect(confirm).toBeVisible();
  await expect(create).toBeDisabled();
  await (await openMenu(page)).getByRole('link', { name: '홈', exact: true }).click();
  await expect(page.getByRole('table', { name: '서비스 원장' })).toBeVisible();
  await page.goBack();
  await expect(create).toBeDisabled();
  await confirm.click();
  await expect(create).toBeEnabled();
  expect(writes).toBe(1);
  expect(backend.errors).toEqual([]);
});

test('탭 저장소를 쓸 수 없으면 새 문서에서 키 변경 전에 목록과 감사를 확인한다', async ({ page }, testInfo) => {
  const backend = await mockBackend(page, testInfo);
  await page.addInitScript(() => {
    const save = Storage.prototype.setItem;
    Storage.prototype.setItem = function (name, value) {
      if (name.startsWith('manager.public-key-review')) throw new DOMException('blocked', 'QuotaExceededError');
      save.call(this, name, value);
    };
  });
  await login(page);
  await page.goto('/settings');
  const create = page.getByRole('button', { name: '랜덤 키 생성' });
  await expect(create).toBeDisabled();
  await page.getByRole('button', { name: '목록과 감사 기록을 확인했습니다' }).click();
  await expect(create).toBeEnabled();
  await page.reload();
  await expect(create).toBeDisabled();
  expect(backend.errors).toEqual([]);
});

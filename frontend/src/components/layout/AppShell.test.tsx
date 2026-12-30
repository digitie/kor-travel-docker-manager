import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { parseAdminRoles } from '@kor-travel/ui/admin-identity';
import AppShell, { SIDEBAR_COLLAPSED_KEY } from './AppShell';
import { APP_AREA, managerMenuGroups } from './managerMenu';

const props = () => ({ isLoggingOut: false, onLogout: vi.fn(),
  onOpenBackupHistory: vi.fn(), onOpenCommandPalette: vi.fn(), onOpenRuntimePins: vi.fn(), onOpenSourceStatus: vi.fn() });

afterEach(() => { cleanup(); localStorage.clear(); });

it('상단 바 한 줄에 "영역 - 페이지" 제목과 작은 설명을 두고 문서 제목도 맞춘다', () => {
  render(<AppShell {...props()} description="페이지 설명">본문</AppShell>);
  const heading = screen.getByRole('heading', { level: 1 });
  expect(heading).toHaveTextContent(`${APP_AREA} - 홈`);
  expect(heading.closest('[data-slot="admin-shell-header"]')).toHaveTextContent('페이지 설명');
  expect(document.title).toBe(`${APP_AREA} - 홈`);
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
});

it('기존 "1"/"0" 접힘 저장 형식을 이어 쓰고 접힌 rail에도 로그아웃을 남긴다', async () => {
  localStorage.setItem(SIDEBAR_COLLAPSED_KEY, '0');
  const user = userEvent.setup();
  const handlers = props();
  render(<AppShell {...handlers}>본문</AppShell>);
  const rail = document.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!;
  const brand = (name = `${APP_AREA} 홈`) => within(rail).getByRole('link', { name });
  expect(brand()).toHaveAttribute('data-slot', 'admin-brand-link');
  expect(brand()).toHaveAttribute('href', '/');
  expect(brand()).toHaveAttribute('title', APP_AREA);
  expect(brand()).toHaveClass('manager-brand');
  expect(brand()).toHaveTextContent(APP_AREA);
  await user.click(within(rail).getByRole('button', { name: '메뉴 접기' }));
  expect(localStorage.getItem(SIDEBAR_COLLAPSED_KEY)).toBe('1');
  expect(rail).toHaveAttribute('data-collapsed', 'true');
  const compact = brand(`DM — ${APP_AREA} 홈`);
  expect(compact).toHaveTextContent('DM');
  expect(compact).toHaveAttribute('href', '/');
  const logout = within(rail).getByRole('button', { name: '로그아웃' });
  expect(logout).toHaveAttribute('data-slot', 'admin-logout-button');
  await user.click(logout);
  expect(handlers.onLogout).toHaveBeenCalledTimes(1);
  await user.click(within(rail).getByRole('button', { name: '백업 이력' }));
  expect(handlers.onOpenBackupHistory).toHaveBeenCalledTimes(1);
});

it('메뉴에 없는 앵커로 옮겨도 홈을 선택한 채로 둔다', () => {
  const current = () => within(document.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!)
    .getAllByRole('link').filter((link) => link.getAttribute('aria-current')).map((link) => link.textContent);
  try {
    window.location.hash = '#main-content';
    render(<AppShell {...props()}>본문</AppShell>);
    expect(current()).toEqual(['홈']);
    cleanup();
    window.location.hash = '#plane-alerts';
    render(<AppShell {...props()}>본문</AppShell>);
    expect(current()).toEqual(['수집 경보']);
  } finally {
    window.location.hash = '';
  }
});

it('인증 재확인 중에는 로그아웃 진행을 표시하고 재진입을 차단한다', async () => {
  const user = userEvent.setup();
  const handlers = props();
  const { rerender } = render(<AppShell {...handlers} isLoggingOut>본문</AppShell>);
  const rail = document.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!;
  const logout = () => within(rail).getByRole('button', { name: '로그아웃' });
  expect(logout()).toHaveAttribute('aria-busy', 'true');
  expect(logout()).toBeEnabled();
  expect(logout()).toHaveAttribute('aria-disabled', 'true');
  await user.click(logout());
  expect(handlers.onLogout).not.toHaveBeenCalled();
  rerender(<AppShell {...handlers}>본문</AppShell>);
  expect(logout()).toHaveAttribute('aria-disabled', 'false');
  await user.click(logout());
  expect(handlers.onLogout).toHaveBeenCalledTimes(1);
});

it('공통 메뉴 순서(홈 → 도메인 → 시스템)와 표준 라벨 "설정"을 쓰고 동작 항목은 그대로 연다', async () => {
  const handlers = props();
  const groups = managerMenuGroups(handlers);
  expect(groups.map((group) => [group.id, group.label])).toEqual([
    ['home', undefined], ['services', '서비스 관리'], ['tools', '운영 도구'], ['system', '시스템'],
  ]);
  expect(groups.at(-1)!.items.map((item) => item.label)).toEqual(['설정']);

  const user = userEvent.setup();
  render(<AppShell {...handlers}>본문</AppShell>);
  const rail = document.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!;
  expect(rail).toHaveAttribute('data-tone', 'brand');
  expect(within(rail).getByRole('link', { name: '설정' })).toHaveAttribute('href', '/settings');
  await user.click(within(rail).getByRole('button', { name: /빠른 명령/ }));
  expect(handlers.onOpenCommandPalette).toHaveBeenCalledTimes(1);
  expect(within(rail).getByRole('link', { name: '앱별 상태' })).toHaveAttribute('href', '#service-groups');
});

it('rail 하단에 로그인 계정과 역할 라벨을 보이고 역할이 없으면 "권한 없음"이다', () => {
  const { rerender } = render(<AppShell {...props()} roles={parseAdminRoles(['viewer', 'operator'])} username="admin">본문</AppShell>);
  const rail = document.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!;
  const identity = within(rail).getByTestId('admin-identity');
  expect(identity).toHaveTextContent('admin');
  expect(identity).toHaveTextContent('조회자, 운영자');
  expect(identity).not.toHaveTextContent('operator');
  rerender(<AppShell {...props()} roles={parseAdminRoles([])} username="admin">본문</AppShell>);
  expect(within(rail).getByTestId('admin-identity')).toHaveTextContent('권한 없음');
});

it('역할 응답 형식이 틀리면 셸을 유지한 채 "권한 확인 불가"와 다시 시도 안내를 보인다(AC-17)', async () => {
  const user = userEvent.setup();
  const onRetryRoles = vi.fn();
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
  render(
    <AppShell {...props()} roles={parseAdminRoles(undefined)} username="admin" onRetryRoles={onRetryRoles}>
      본문
    </AppShell>,
  );
  const rail = document.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!;
  expect(within(rail).getByTestId('admin-identity')).toHaveTextContent('권한 확인 불가');
  expect(screen.getByText('본문')).toBeInTheDocument();
  const notice = screen.getByTestId('admin-roles-notice');
  await user.click(within(notice).getByRole('button'));
  expect(onRetryRoles).toHaveBeenCalledTimes(1);
  warn.mockRestore();
});

it('설정에서는 시스템 설정만 활성화하고 각 서비스 링크는 홈의 앵커를 가리킨다', () => {
  render(<AppShell {...props()} settingsPage>본문</AppShell>);
  const rail = within(document.querySelector<HTMLElement>('[data-slot="admin-shell-rail"]')!);
  expect(document.title).toBe('Docker Manager - 설정');
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(document.title);
  expect(rail.getByRole('link', { current: 'page' })).toHaveAccessibleName('설정');
  expect(rail.getByRole('link', { name: '홈' })).toHaveAttribute('href', '/');
  expect(rail.getByRole('link', { name: '서비스 원장' })).toHaveAttribute('href', '/#service-ledger');
  expect(rail.getByRole('link', { name: '앱별 상태' })).toHaveAttribute('href', '/#service-groups');
  expect(rail.getByRole('link', { name: '수집 경보' })).toHaveAttribute('href', '/#plane-alerts');
});

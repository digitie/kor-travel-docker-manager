import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { AdminLogoutButton } from '@kor-travel/ui/admin-shell';

vi.mock('next/dynamic', () => ({ default: () => () => null }));
vi.mock('./layout/AppShell', () => ({
  default: ({ children, onLogout, isLoggingOut, username }: {
    children: ReactNode; onLogout: () => Promise<void>; isLoggingOut: boolean;
    username: string;
  }) =>
    <div><span>{username} 설정</span><AdminLogoutButton pending={isLoggingOut} onLogout={onLogout} />{children}</div>,
}));

import DashboardClient from './DashboardClient';
import SettingsPage from '@/app/settings/page';

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
  status, headers: { 'Content-Type': 'application/json' },
});
class Socket {
  static OPEN = 1;
  static instances: Socket[] = [];
  readyState = 0;
  onopen: (() => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() { Socket.instances.push(this); }
  open() { this.readyState = 1; this.onopen?.(); }
  close() { this.readyState = 3; this.onclose?.({ code: 1000 }); }
}
let client: QueryClient;
let logout: ReturnType<typeof deferred<Response>>;
let logoutQueue: ReturnType<typeof deferred<Response>>[];
let authNext: ReturnType<typeof deferred<Response>> | null;
let pendingContainers: boolean;
let authenticated: boolean;
let aborted: boolean;
let calls: string[];
let steps: string[];
beforeEach(() => {
  Socket.instances = [];
  logout = deferred<Response>();
  logoutQueue = [];
  authNext = null;
  pendingContainers = false;
  authenticated = true;
  aborted = false;
  calls = [];
  steps = [];
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } } });
  vi.stubGlobal('WebSocket', Socket);
  vi.stubGlobal('fetch', vi.fn((address: string, init?: RequestInit) => {
    const path = new URL(address).pathname;
    calls.push(path);
    if (path === '/api/v1/auth/me') return authNext?.promise ?? Promise.resolve(json({
      authenticated, username: 'test-user', expires_at: '2099-01-01T00:00:00Z',
    }));
    if (path === '/api/v1/admin/public-api-keys') return Promise.resolve(json([]));
    if (path === '/api/v1/admin/login-audit-events') return Promise.resolve(json([{
      audit_event_id: 'example', event_type: 'login', attempted_username: 'previous', outcome: 'succeeded',
    }]));
    if (path === '/api/v1/auth/login') { authenticated = true; return Promise.resolve(json({ ok: true })); }
    if (path === '/api/v1/auth/logout') { steps.push('logout_post'); return (logoutQueue.shift() ?? logout).promise; }
    if (path === '/api/v1/containers') {
      if (!pendingContainers) return Promise.resolve(json([]));
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          aborted = true; steps.push('containers_abort');
          reject(new DOMException('취소', 'AbortError'));
        }, { once: true });
      });
    }
    if (path === '/api/v1/targets') return Promise.resolve(json([]));
    if (path === '/api/v1/system/disk-usage') return Promise.resolve(json({ state: 'unknown', summary: { text: '확인 불가', detail: '합성 관측' } }));
    if (path === '/health') return Promise.resolve(json({ status: 'ok' }));
    throw new Error('예상하지 않은 합성 요청');
  }));
});
afterEach(() => { cleanup(); client.clear(); vi.unstubAllGlobals(); });

async function mount(openSocket = true) {
  render(<QueryClientProvider client={client}><DashboardClient /></QueryClientProvider>);
  await screen.findByRole('button', { name: '로그아웃' });
  await waitFor(() => expect(Socket.instances).toHaveLength(1));
  if (openSocket) await act(async () => { Socket.instances[0].open(); });
}
const containerCalls = () => calls.filter(path => path === '/api/v1/containers').length;

it('로그아웃 요청과 인증 재조회 중 폴링·WS를 멈추고 성공 뒤 로그인 화면에 남는다', async () => {
  await mount();
  localStorage.removeItem('manager.admin.logout');
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toContain('logout_post'));
  const before = containerCalls();
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(containerCalls()).toBe(before);
  expect(Socket.instances[0].readyState).toBe(3);
  await act(async () => { logout.resolve(json({ ok: true })); });
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(containerCalls()).toBe(before);
  expect(Socket.instances).toHaveLength(1);
  await act(async () => { authNext!.resolve(json({ detail: '미인증' }, 401)); });
  await screen.findByLabelText('비밀번호');
  expect(localStorage.getItem('manager.admin.logout')).not.toBeNull();
  expect(screen.queryByRole('button', { name: '로그아웃' })).not.toBeInTheDocument();
  expect(Socket.instances).toHaveLength(1);
});

it('이미 진행 중인 containers fetch의 AbortSignal을 POST보다 먼저 취소한다', async () => {
  pendingContainers = true;
  await mount(false);
  await waitFor(() => expect(containerCalls()).toBe(1));
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toContain('logout_post'));
  expect(aborted).toBe(true);
  expect(steps.indexOf('containers_abort')).toBeLessThan(steps.indexOf('logout_post'));
  authNext = deferred<Response>();
  await act(async () => { logout.resolve(json({ ok: true })); });
  await act(async () => { authNext!.resolve(json({ detail: '미인증' }, 401)); });
});

it('로그아웃 실패 뒤 실제 세션이 살아 있으면 읽기·WS와 재시도 버튼을 복구한다', async () => {
  await mount();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toContain('logout_post'));
  await act(async () => { logout.resolve(json({ detail: '합성 실패' }, 503)); });
  const message = '로그아웃하지 못했습니다. 다시 시도해 주세요.';
  const alert = (await screen.findByText(message)).closest('[role="alert"]');
  expect(alert).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '로그아웃' })).toHaveAccessibleDescription(message);
  expect(document.body).not.toHaveTextContent('합성 실패');
  await waitFor(() => expect(Socket.instances).toHaveLength(2));
  expect(screen.getByRole('button', { name: '로그아웃' })).toHaveAttribute('aria-disabled', 'false');
  const recovered = containerCalls();
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(containerCalls()).toBeGreaterThan(recovered);
  await act(async () => { Socket.instances[1].open(); });
  expect(calls.filter(path => path === '/api/v1/auth/logout')).toHaveLength(1);

  const retry = deferred<Response>();
  logoutQueue = [retry];
  authenticated = false;
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toEqual(['logout_post', 'logout_post']));
  expect(alert).not.toBeInTheDocument();
  await act(async () => { retry.resolve(json({ ok: true })); });
  await screen.findByLabelText('비밀번호');
  expect(Socket.instances).toHaveLength(2);
});

it('인증 재확인도 실패하면 이전 세션 캐시로 읽기를 재개하지 않고 로그아웃 재시도는 허용한다', async () => {
  await mount();
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toContain('logout_post'));
  await act(async () => { logout.resolve(json({ ok: true })); });
  await act(async () => { authNext!.resolve(json({ detail: '합성 재확인 실패' }, 503)); });
  await waitFor(() => expect(screen.getByRole('button', { name: '로그아웃' })).toHaveAttribute('aria-disabled', 'false'));
  const before = containerCalls();
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(containerCalls()).toBe(before);
  expect(Socket.instances).toHaveLength(1);
  expect(Socket.instances[0].readyState).toBe(3);
  expect(await screen.findByText(/^인증 상태 확인 실패/)).toBeInTheDocument();
  const retry = deferred<Response>();
  logoutQueue = [retry];
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toHaveLength(2));
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(containerCalls()).toBe(before);
  await act(async () => { retry.resolve(json({ ok: true })); });
  await act(async () => { authNext!.resolve(json({ detail: '미인증' }, 401)); });
  await screen.findByLabelText('비밀번호');
  expect(Socket.instances).toHaveLength(1);
});

it('로그아웃 재확인 장애 뒤 로그인 화면으로 전환됐다가 새 로그인하면 관측 차단을 해제한다', async () => {
  await mount();
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toContain('logout_post'));
  await act(async () => { logout.resolve(json({ ok: true })); });
  await act(async () => { authNext!.resolve(json({ detail: '합성 재확인 실패' }, 503)); });
  await screen.findByText(/^인증 상태 확인 실패/);
  authNext = null;
  authenticated = false;
  await act(async () => { await client.invalidateQueries({ queryKey: ['auth-me'] }); });
  await screen.findByLabelText('비밀번호');
  const before = containerCalls();
  fireEvent.change(screen.getByLabelText('아이디'), { target: { value: 'test-user' } });
  fireEvent.change(screen.getByLabelText('비밀번호'), { target: { value: 'fixture-only' } });
  fireEvent.click(screen.getByRole('button', { name: '로그인' }));
  await screen.findByRole('button', { name: '로그아웃' });
  await waitFor(() => expect(Socket.instances).toHaveLength(2));
  await waitFor(() => expect(containerCalls()).toBeGreaterThan(before));
});

it.each([503, 401, 200])('새 로그인 뒤 인증 재확인이 %s이면 읽기 차단을 성공으로 해제하지 않는다', async (status) => {
  await mount();
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toContain('logout_post'));
  await act(async () => { logout.resolve(json({ ok: true })); });
  await act(async () => { authNext!.resolve(json({ detail: '합성 재확인 실패' }, 503)); });
  await screen.findByText(/^인증 상태 확인 실패/);
  authNext = null;
  authenticated = false;
  await act(async () => { await client.invalidateQueries({ queryKey: ['auth-me'] }); });
  await screen.findByLabelText('비밀번호');
  const before = containerCalls();
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  const loginStart = calls.length;
  authNext = deferred<Response>();
  fireEvent.change(screen.getByLabelText('아이디'), { target: { value: 'test-user' } });
  fireEvent.change(screen.getByLabelText('비밀번호'), { target: { value: 'fixture-only' } });
  fireEvent.click(screen.getByRole('button', { name: '로그인' }));
  await waitFor(() => expect(calls.filter(path => path === '/api/v1/auth/me')).toHaveLength(4));
  await act(async () => { authNext!.resolve(json({ authenticated: false, detail: '합성 미확인' }, status)); });
  await waitFor(() => expect(screen.getByRole('button', { name: '로그인' })).toBeEnabled());
  expect(screen.getByRole('alert')).toHaveTextContent('로그인하지 못했습니다. 잠시 후 다시 시도해 주세요.');
  expect(calls.slice(loginStart)).toEqual(['/api/v1/auth/login', '/api/v1/auth/me']);
  expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['containers'] });
  invalidate.mockRestore();
  // 이후 별도 인증 캐시 갱신이 오더라도 실패한 onLogin이 latch를 미리 풀면 안 된다.
  authNext = null;
  await act(async () => { await client.invalidateQueries({ queryKey: ['auth-me'] }); });
  await screen.findByRole('button', { name: '다시 확인' });
  expect(screen.queryByText('test-user 설정')).toBeNull();
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(Socket.instances).toHaveLength(1);
  expect(containerCalls()).toBe(before);
});


it('버튼 뒤 빠른 명령 재진입을 막고 인증 재확인이 끝난 뒤 의도한 재시도만 허용한다', async () => {
  const retry = deferred<Response>();
  logoutQueue = [logout, retry];
  await mount();
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toHaveLength(1));
  const before = containerCalls();
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
  const palette = await screen.findByRole('dialog', { name: '빠른 명령' });
  fireEvent.click(within(palette).getByText('로그아웃'));
  await act(async () => {});
  expect(steps).toHaveLength(1);
  await act(async () => { logout.resolve(json({ detail: '합성 첫 실패' }, 503)); });
  await waitFor(() => expect(calls.filter(path => path === '/api/v1/auth/me')).toHaveLength(2));
  // POST가 끝나도 인증 재확인 중에는 다른 진입점이 guard를 풀지 않는다.
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
  fireEvent.click(within(await screen.findByRole('dialog', { name: '빠른 명령' })).getByText('로그아웃'));
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(steps).toHaveLength(1);
  expect(containerCalls()).toBe(before);
  expect(Socket.instances).toHaveLength(1);
  await act(async () => { authNext!.resolve(json({ authenticated: true, username: 'test-user', expires_at: '2099-01-01T00:00:00Z' })); });
  await waitFor(() => expect(screen.getByRole('button', { name: '로그아웃' })).toHaveAttribute('aria-disabled', 'false'));
  await waitFor(() => expect(Socket.instances).toHaveLength(2));
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toHaveLength(2));
  const retryReads = containerCalls();
  await act(async () => { retry.resolve(json({ ok: true })); });
  await act(async () => { await client.invalidateQueries({ queryKey: ['containers'] }); });
  expect(containerCalls()).toBe(retryReads);
  expect(Socket.instances).toHaveLength(2);
  await act(async () => { authNext!.resolve(json({ detail: '미인증' }, 401)); });
  await screen.findByLabelText('비밀번호');
});

it('빠른 명령에서도 로그아웃 거절을 처리하고 서버 원문을 노출하지 않는다', async () => {
  await mount();
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
  fireEvent.click(within(await screen.findByRole('dialog', { name: '빠른 명령' })).getByText('로그아웃'));
  await waitFor(() => expect(steps).toEqual(['logout_post']));
  await act(async () => { logout.resolve(json({ detail: '합성 명령 실패' }, 503)); });
  // Radix Toast는 스크린리더용 사본도 그리므로 보이는 알림 영역 안에서 찾는다.
  expect(await within(screen.getByRole('region', { name: /^알림/ })).findByText('로그아웃하지 못했습니다.')).toBeVisible();
  expect(document.body).not.toHaveTextContent('합성 명령 실패');
  await waitFor(() => expect(Socket.instances).toHaveLength(2));
});

it('같은 렌더 프레임에서 빠른 명령을 두 번 실행해도 로그아웃은 한 번만 보낸다', async () => {
  await mount();
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
  const command = within(await screen.findByRole('dialog', { name: '빠른 명령' })).getByText('로그아웃');
  act(() => {
    fireEvent.click(command);
    fireEvent.click(command);
  });
  await waitFor(() => expect(steps).toContain('logout_post'));
  expect(steps).toHaveLength(1);
  authenticated = false;
  await act(async () => { logout.resolve(json({ ok: true })); });
  await screen.findByLabelText('비밀번호');
  expect(Socket.instances).toHaveLength(1);
});

it.each(['storage', '4401'])('%s 세션 무효화는 다시 확인하고 로그아웃을 전파하지 않는다', async (source) => {
  await mount();
  localStorage.removeItem('manager.admin.logout');
  authenticated = false;
  act(() => {
    if (source === 'storage') window.dispatchEvent(new StorageEvent('storage', { key: 'manager.admin.logout' }));
    else Socket.instances[0].onclose?.({ code: 4401 });
  });
  await screen.findByLabelText('비밀번호');
  expect(calls.filter(path => path === '/api/v1/auth/me')).toHaveLength(2);
  expect(steps).not.toContain('logout_post');
  expect(localStorage.getItem('manager.admin.logout')).toBeNull();
});

it.each([403, 503])('관리자 배경 재확인 %s 뒤 이전 설정을 폐기하고 새 계정으로 복구한다', async (status) => {
  const verified = (username: string, roles: string[]) =>
    json({ authenticated: true, username, roles, expires_at: '2099-01-01T00:00:00Z' });
  authNext = deferred<Response>();
  authNext.resolve(verified('first', ['admin']));
  mountSettings();
  await screen.findByText('로그인 · previous');
  fireEvent.change(screen.getByLabelText('현재 비밀번호'), { target: { value: 'fixture' } });

  async function recheck(response: Response) {
    authNext = deferred<Response>();
    authNext.resolve(response);
    await act(async () => { await client.invalidateQueries({ queryKey: ['auth-me'] }); });
  }
  await recheck(json({ detail: 'private detail' }, status));
  await waitFor(() => expect(screen.queryByLabelText('현재 비밀번호')).toBeNull());
  expect(screen.queryByText('로그인 · previous')).toBeNull();
  expect(screen.queryByText('first 설정')).toBeNull();
  expect(document.body).not.toHaveTextContent('private detail');
  expect(Socket.instances).toHaveLength(0);

  expect(client.getQueryData(['targets'])).toBeUndefined();
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '다시 확인' }));
  expect(screen.queryByText('first 설정')).toBeNull();
  await act(async () => { authNext!.resolve(verified('first', ['admin'])); });
  await screen.findByText('first 설정');
  expect(await screen.findByLabelText('현재 비밀번호')).toHaveValue('');
  await screen.findByText('로그인 · previous');
  await recheck(json({}, status));
  await screen.findByText('관리자 권한을 확인하지 못했습니다.');
  await recheck(verified('second', ['viewer']));
  await screen.findByText('second 설정');
  expect(await screen.findByText('관리자만 볼 수 있습니다.')).toBeVisible();
  expect(screen.queryByText('로그인 · previous')).toBeNull();
  expect(screen.queryByLabelText('현재 비밀번호')).toBeNull();
  expect(calls.filter(path => path === '/api/v1/admin/login-audit-events')).toHaveLength(2);
});

it('로그아웃과 재검증이 모두 실패해도 명시적 재확인이 성공하면 조회와 설정을 복구한다', async () => {
  await mount();
  authNext = deferred<Response>();
  fireEvent.click(screen.getByRole('button', { name: '로그아웃' }));
  await waitFor(() => expect(steps).toContain('logout_post'));
  await act(async () => { logout.resolve(json({}, 503)); });
  await act(async () => { authNext!.resolve(json({}, 503)); });
  const retry = await screen.findByRole('button', { name: '다시 확인' });
  const before = containerCalls();
  authNext = deferred<Response>();
  fireEvent.click(retry);
  await waitFor(() => expect(calls.filter(path => path === '/api/v1/auth/me')).toHaveLength(3));
  expect(containerCalls()).toBe(before);
  expect(Socket.instances).toHaveLength(1);
  await act(async () => {
    authNext!.resolve(json({
      authenticated: true, username: 'verified', roles: ['admin'], expires_at: '2099-01-01T00:00:00Z',
    }));
  });
  await waitFor(() => expect(containerCalls()).toBeGreaterThan(before));
  await waitFor(() => expect(Socket.instances).toHaveLength(2));
  cleanup();
  mountSettings();
  expect(await screen.findByLabelText('현재 비밀번호')).toBeVisible();
  expect(steps).toEqual(['logout_post']);
});

function mountSettings() {
  render(<QueryClientProvider client={client}><SettingsPage /></QueryClientProvider>);
}

function settingsSession(roles: unknown, expires_at = '2099-01-01T00:00:00Z') {
  authNext = deferred<Response>();
  authNext.resolve(json({ authenticated: true, username: 'settings-user', roles, expires_at }));
}

it.each(['viewer', 'operator'])('직접 설정 진입 시 %s는 목록만 한 번 읽고 소켓과 관리 작업은 열지 않는다', async role => {
  settingsSession([role]);
  mountSettings();
  await screen.findByText('발급한 공개 API 키가 없습니다.');
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(screen.queryByLabelText('현재 비밀번호')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Docker 데몬 점검' })).toBeNull();
  expect(calls).toEqual(['/api/v1/auth/me', '/api/v1/admin/public-api-keys']);
  expect(Socket.instances).toHaveLength(0);
});

it.each([
  { roles: [], expiry: undefined },
  { roles: 'admin', expiry: undefined },
  { roles: ['admin'], expiry: '' },
  { roles: ['admin'], expiry: 'expired' },
  { roles: ['admin'], expiry: '2000-01-01T00:00:00Z' },
])('역할이나 세션을 확인할 수 없으면 설정 요청이 없다 ($roles, $expiry)', async ({ roles, expiry }) => {
  settingsSession(roles, expiry);
  mountSettings();
  await screen.findByText('settings-user 설정');
  expect(screen.queryByLabelText('현재 비밀번호')).toBeNull();
  expect(calls).toEqual(['/api/v1/auth/me']);
});

it.each(['history', 'storage'])('%s 복원·무효화 중 이전 계정의 인증 정보와 입력을 버린다', async source => {
  settingsSession(['admin']);
  mountSettings();
  await screen.findByText('로그인 · previous');
  fireEvent.change(screen.getByLabelText('현재 비밀번호'), { target: { value: 'fixture' } });
  authNext = deferred<Response>();
  act(() => {
    if (source === 'storage') window.dispatchEvent(new StorageEvent('storage', { key: 'manager.admin.logout' }));
    else window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }));
  });
  await waitFor(() => expect(screen.queryByLabelText('현재 비밀번호')).toBeNull());
  expect(screen.queryByText('로그인 · previous')).toBeNull();
  if (source === 'history') act(() => { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); });
  await waitFor(() => expect(calls.filter(path => path === '/api/v1/auth/me')).toHaveLength(2));
  expect(screen.queryByLabelText('현재 비밀번호')).toBeNull();
  await act(async () => { authNext!.resolve(json({}, 401)); });
  await screen.findByLabelText('비밀번호');
  expect(calls.filter(path => path.startsWith('/api/v1/admin/'))).toHaveLength(2);
  expect(Socket.instances).toHaveLength(0);
});

it('설정 페이지의 만료 경계에서 기존 감사·비밀번호를 지우고 다시 인증한다', async () => {
  vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] });
  try {
    settingsSession(['admin'], new Date(Date.now() + 60_000).toISOString());
    mountSettings();
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(screen.getByText('로그인 · previous')).toBeVisible();
    fireEvent.change(screen.getByLabelText('현재 비밀번호'), { target: { value: 'fixture' } });
    authNext = deferred<Response>();
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    expect(screen.queryByText('로그인 · previous')).toBeNull();
    expect(screen.queryByLabelText('현재 비밀번호')).toBeNull();
    expect(calls.filter(path => path === '/api/v1/auth/me')).toHaveLength(2);
    await act(async () => { authNext!.resolve(json({}, 401)); await vi.advanceTimersByTimeAsync(100); });
    expect(screen.getByLabelText('비밀번호')).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});

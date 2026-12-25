import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';

vi.mock('next/dynamic', () => ({ default: () => () => null }));
vi.mock('./layout/AppShell', () => ({ default: ({ children }: { children: ReactNode }) => <main tabIndex={-1}>{children}</main> }));

import DashboardClient from './DashboardClient';

const row = { ports: [], networks: [], volumes: [], env: {} };
const containers = [
  { id: 'api', name: 'api', display_name: '도는 서비스', status: 'running', state: 'running', ports: [], config: { ...row, ports: ['8080:80'] } },
  { id: 'down', name: 'down', display_name: '멈춘 서비스', status: 'exited', state: 'exited', ports: [], config: row },
];
const json = (value: unknown) => new Response(JSON.stringify(value), { headers: { 'Content-Type': 'application/json' } });
let writes: string[];
let finish: () => void;

beforeEach(() => {
  writes = [];
  // 쓰기 응답은 finish를 부를 때까지 오지 않는다. 그동안 단추는 진행 중이다.
  const held = new Promise<void>((resolve) => { finish = resolve; });
  vi.stubGlobal('WebSocket', class { static OPEN = 1; close() {} });
  vi.stubGlobal('fetch', vi.fn(async (address: string, init?: RequestInit) => {
    const path = new URL(address, 'http://localhost').pathname;
    if ((init?.method ?? 'GET') !== 'GET') {
      writes.push(`${path} ${String(init?.body ?? '')}`);
      await held;
      return json({});
    }
    if (path.endsWith('/auth/me')) return json({ authenticated: true, username: 'tester', roles: ['admin'] });
    if (path.endsWith('/containers')) return json(containers);
    if (path.endsWith('/targets')) return json([{ id: 'app', containers: ['api', 'down'] }]);
    if (path.endsWith('/disk-usage')) return json({ state: 'ok', summary: { state: 'ok', text: '정리 시 약 1 GB 확보 가능', detail: '' } });
    return json({});
  }));
});
afterEach(() => { finish(); cleanup(); vi.unstubAllGlobals(); });

async function open(name: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><DashboardClient /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole('checkbox', { name: '중지 항목 포함' }));
  const table = await screen.findByRole('table', { name: '서비스 원장' });
  return within((await within(table).findByText(name)).closest('tr')!);
}

/** 진행 중 단추는 초점을 지키되 다시 누르거나 Enter를 쳐도 보내지 않는다. */
async function expectBusyButtonStaysQuiet(button: HTMLElement) {
  await waitFor(() => expect(button).toHaveAttribute('aria-busy', 'true'));
  expect(button).not.toHaveProperty('disabled', true);
  button.focus();
  expect(button).toHaveFocus();
  await userEvent.keyboard('{Enter}{Enter} ');
  await userEvent.click(button);
  expect(button).toHaveFocus();
}

it('시작: 다시 그리기 전에 연달아 눌러도 한 번만 보낸다', async () => {
  const actions = await open('멈춘 서비스');
  const start = actions.getByRole('button', { name: '시작' });
  fireEvent.click(start);
  fireEvent.click(start);
  await expectBusyButtonStaysQuiet(start);
  expect(writes).toEqual(['/api/v1/containers/down/action {"action":"start"}']);
});

it.each([['중지', 'stop'], ['재시작', 'restart']])('%s: 확인을 두 번 누르고 Enter를 쳐도 한 번만 보낸다', async (name, action) => {
  const actions = await open('도는 서비스');
  const button = actions.getByRole('button', { name });
  await userEvent.click(button);
  const confirm = within(await screen.findByRole('alertdialog')).getByRole('button', { name });
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await expectBusyButtonStaysQuiet(button);
  expect(writes).toEqual([`/api/v1/containers/api/action {"action":"${action}"}`]);
  // 같은 행의 다른 동작은 끝날 때까지 막는다.
  expect(actions.getByRole('button', { name: name === '중지' ? '재시작' : '중지' })).toBeDisabled();
});

it('앱 묶음 재시작: 진행 중에는 다시 묻지도 보내지도 않는다', async () => {
  const actions = await open('도는 서비스');
  const button = within(screen.getByRole('region', { name: '앱별 상태' })).getByRole('button', { name: '재시작' });
  await userEvent.click(button);
  const confirm = within(await screen.findByRole('alertdialog')).getByRole('button', { name: '재시작' });
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await expectBusyButtonStaysQuiet(button);
  expect(screen.queryByRole('alertdialog')).toBeNull();
  // 중지한 컨테이너를 뒤이은 재시작이 다시 켜지 않게 개별 동작도 끝날 때까지 막는다.
  for (const name of ['중지', '재시작']) expect(actions.getByRole('button', { name })).toBeDisabled();
  expect(writes).toHaveLength(1);
});

it('개별 동작이 도는 동안에는 앱 묶음을 재시작하지 않는다', async () => {
  const actions = await open('멈춘 서비스');
  fireEvent.click(actions.getByRole('button', { name: '시작' }));
  const button = within(screen.getByRole('region', { name: '앱별 상태' })).getByRole('button', { name: '재시작' });
  await waitFor(() => expect(button).toBeDisabled());
  expect(writes).toHaveLength(1);
});

it('기본값 원복: 확인을 연달아 눌러도 한 번만 보낸다', async () => {
  const actions = await open('도는 서비스');
  await userEvent.click(actions.getByRole('button', { name: '설정' }));
  const dialog = within(await screen.findByRole('dialog', { name: '컨테이너 설정 변경' }));
  const reset = dialog.getByRole('button', { name: '기본값 원복' });
  await userEvent.click(reset);
  const confirm = within(await screen.findByRole('alertdialog')).getByRole('button', { name: '기본값으로 원복' });
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await expectBusyButtonStaysQuiet(reset);
  expect(writes).toHaveLength(1);
});

it('설정 반영: 입력 칸의 Enter, 폼 제출, 단추를 겹쳐도 한 번만 보낸다', async () => {
  const actions = await open('도는 서비스');
  await userEvent.click(actions.getByRole('button', { name: '설정' }));
  const dialog = within(await screen.findByRole('dialog', { name: '컨테이너 설정 변경' }));
  const field = dialog.getByLabelText('포트 매핑 1');
  const submit = dialog.getByRole('button', { name: '적용 및 재생성' });
  await userEvent.type(field, '{Enter}');
  fireEvent.submit(field.closest('form')!);
  await expectBusyButtonStaysQuiet(submit);
  await userEvent.type(field, '{Enter}');
  fireEvent.submit(field.closest('form')!);
  expect(writes).toHaveLength(1);
  expect(dialog.getByRole('button', { name: '기본값 원복' })).toBeDisabled();
});

it('Dagster 제어: 확인을 연달아 눌러도 한 번만 보낸다', async () => {
  containers.push({ id: 'app-dagster-code-server', name: 'app-dagster', display_name: '수집 서비스', status: 'running', state: 'running', ports: [], config: row });
  try {
    const actions = await open('수집 서비스');
    await userEvent.click(actions.getByTitle(/^inspect 상세/));
    const controls = within(await screen.findByRole('group', { name: 'Dagster 서비스 제어' }));
    const [restart] = controls.getAllByRole('button').filter((button) => button.textContent !== '서비스 로그');
    await userEvent.click(restart);
    const confirm = within(await screen.findByRole('alertdialog')).getAllByRole('button').at(-1)!;
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes).toEqual(['/api/v1/containers/app-dagster-code-server/action {"action":"dagster-restart"}']);
    for (const button of controls.getAllByRole('button', { hidden: true })) {
      if (button.textContent !== '서비스 로그') expect(button).toBeDisabled();
    }
  } finally {
    containers.pop();
  }
});

// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';

import { ApiError, postJson } from '@/lib/api';
import LoginScreen from './LoginScreen';

vi.mock('@/lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  postJson: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.mocked(postJson).mockReset();
});

it('공통 로그인 화면에서 관리자 기본값과 Manager 인증 요청을 유지한다', async () => {
  const user = userEvent.setup();
  const onLogin = vi.fn(async () => {});
  vi.mocked(postJson).mockResolvedValue({ ok: true });
  render(<LoginScreen onLogin={onLogin} />);

  const main = screen.getByRole('main');
  expect(main).toHaveAttribute('data-kt-surface');
  expect(main.querySelector('[data-slot="admin-login-rail"]')).toHaveTextContent('Docker Manager UI');
  expect(main).toHaveTextContent('Docker Manager UI · 내부 전용 콘솔');
  expect(main).toHaveTextContent('Docker 인프라 운영 콘솔에 로그인하세요.');
  expect(screen.getByLabelText('아이디')).toHaveValue('admin');
  await user.type(screen.getByLabelText('비밀번호'), 'fixture-only');
  await user.click(screen.getByRole('button', { name: '로그인' }));

  await waitFor(() => expect(onLogin).toHaveBeenCalledExactlyOnceWith());
  expect(postJson).toHaveBeenCalledExactlyOnceWith('/api/v1/auth/login', {
    username: 'admin', password: 'fixture-only', next: '/',
  });
});

it.each([
  [401, '아이디 또는 비밀번호가 올바르지 않습니다.'],
  [403, '허용되지 않은 요청입니다. 로그인 화면을 새로고침하세요.'],
  [429, '로그인 시도가 너무 많습니다. 잠시 후 다시 시도해 주세요.'],
  [503, '로그인 서비스를 사용할 수 없습니다. 잠시 후 다시 시도해 주세요.'],
  [500, '로그인하지 못했습니다. 잠시 후 다시 시도해 주세요.'],
  [null, '로그인하지 못했습니다. 잠시 후 다시 시도해 주세요.'],
] as const)('인증 실패 %s에서 성공 콜백을 생략하고 입력을 고치면 오류를 지운다', async (status, message) => {
  const user = userEvent.setup();
  const onLogin = vi.fn(async () => {});
  const detail = '화면에 노출하지 않을 오류 원문';
  vi.mocked(postJson).mockRejectedValue(
    status === null ? new TypeError(detail) : new ApiError(status, detail),
  );
  render(<LoginScreen onLogin={onLogin} />);

  await user.type(screen.getByLabelText('비밀번호'), 'fixture-only');
  await user.click(screen.getByRole('button', { name: '로그인' }));
  expect(await screen.findByText(message)).toBeVisible();
  expect(screen.queryByText(detail, { exact: false })).not.toBeInTheDocument();
  expect(onLogin).not.toHaveBeenCalled();
  await user.type(screen.getByLabelText('아이디'), '2');
  expect(screen.queryByText(message)).not.toBeInTheDocument();
});

// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { createOpsSessionEvents } from '@kor-travel/ui/ops';
import type { QueryClient } from '@tanstack/react-query';
import { ApiError, apiJson, setUnauthorizedHandler, type AuthMe } from './api';

const events = createOpsSessionEvents('manager.admin.logout');

export async function readAdminSession({ signal }: { signal: AbortSignal }): Promise<AuthMe> {
  try {
    return await apiJson<AuthMe>('/api/v1/auth/me', { signal, redirectOnUnauthorized: false });
  } catch (error) {
    // 401을 오류로 남기면 이전 인증 성공 값이 유지된다.
    if (error instanceof ApiError && error.status === 401) {
      return { authenticated: false, username: '', expires_at: '' };
    }
    throw error;
  }
}

export function watchAdminSession(client: QueryClient, loggingOut: () => boolean) {
  const unsubscribe = events.subscribe(() => {
    // 직접 로그아웃 중이면 기존 onSettled가 한 번만 재확인한다.
    if (!loggingOut()) void client.resetQueries({ queryKey: ['auth-me'], exact: true });
  });
  setUnauthorizedHandler(events.invalidate);
  return () => {
    setUnauthorizedHandler(null);
    unsubscribe();
  };
}

export async function logoutAdminSession() {
  const result = await apiJson<{ ok: boolean }>('/api/v1/auth/logout', { method: 'POST' });
  if (result.ok) events.logout();
  return result;
}

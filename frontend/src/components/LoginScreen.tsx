'use client';

// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { AdminLoginPage, type AdminLoginResult, type LoginSubmission } from '@kor-travel/ui/login-form';
import { APP_AREA } from '@/components/layout/AppShell';
import { RAIL_SERVICE } from '@/components/layout/managerMenu';
import { ApiError, postJson } from '@/lib/api';

async function authenticate({ credentials }: LoginSubmission): Promise<AdminLoginResult> {
  try {
    await postJson('/api/v1/auth/login', { ...credentials, next: '/' });
    return { ok: true };
  } catch (error) {
    return error instanceof ApiError ? { ok: false, status: error.status } : { ok: false };
  }
}

export default function LoginScreen({ onLogin }: { onLogin: () => Promise<void> }) {
  return (
    <AdminLoginPage
      brand={APP_AREA}
      description="Docker 인프라 운영 콘솔에 로그인하세요."
      railService={RAIL_SERVICE}
      surfaceClassName="bg-page"
      defaultUsername="admin"
      authenticate={authenticate}
      onAuthenticated={() => onLogin()}
    />
  );
}

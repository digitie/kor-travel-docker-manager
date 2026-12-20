import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { renderWithQueryClient } from '@/test-utils';
import { ApiError, LoginAuditEvent, PublicApiKeySummary } from '@/lib/api';
import AdminSettingsPanel from './AdminSettingsPanel';

// 이 컴포넌트는 react-query를 쓰지 않고 apiJson/postJson/deleteJson을 직접 호출해
// useState를 굴린다. `postJson`/`deleteJson`은 `api.ts` 내부에서 자기 모듈 스코프의
// `apiJson`을 직접 참조하므로(ContainerDetailModal 테스트와 동일한 이유), export 객체의
// `apiJson`만 갈아 끼워서는 `postJson`/`deleteJson` 호출까지 가로챌 수 없다 — 셋 다
// 독립적으로 mock한다.
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return {
    ...actual,
    apiJson: vi.fn(),
    postJson: vi.fn(),
    deleteJson: vi.fn(),
  };
});

import { apiJson, postJson } from '@/lib/api';

const mockedApiJson = vi.mocked(apiJson);
const mockedPostJson = vi.mocked(postJson);

const KEY_ITEM: PublicApiKeySummary = {
  public_api_key_id: 'k1',
  label: '테스트 키',
  key_hint: 'ab12',
  state: 'active',
  created_at: '2026-08-01T00:00:00Z',
};

/** 공개 키/로그인 기록 두 GET을 각자 지정된 결과로 흘려보내는 기본 라우터. 개별
 * 테스트가 특정 경로만 override한다. */
function routeApiJson(overrides: {
  publicKeys?: () => Promise<PublicApiKeySummary[]>;
  auditEvents?: () => Promise<LoginAuditEvent[]>;
}) {
  mockedApiJson.mockImplementation((path: unknown) => {
    const p = String(path);
    if (p === '/api/v1/admin/public-api-keys') {
      return (overrides.publicKeys ?? (() => Promise.resolve([])))();
    }
    if (p.startsWith('/api/v1/admin/login-audit-events')) {
      return (overrides.auditEvents ?? (() => Promise.resolve([])))();
    }
    return Promise.reject(new Error(`unexpected path: ${p}`));
  });
}

describe('AdminSettingsPanel — 오류 표시 분기', () => {
  afterEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it('공개 API 키 목록 새로고침이 성공하면 이전 실패 메시지를 지운다 (loadPublicKeys 시작 시 상태 초기화)', async () => {
    let publicKeysCall = 0;
    routeApiJson({
      publicKeys: () => {
        publicKeysCall += 1;
        if (publicKeysCall === 1) {
          return Promise.reject(
            new ApiError(500, JSON.stringify({ detail: '키 목록을 불러오지 못했습니다.' }), null)
          );
        }
        return Promise.resolve([KEY_ITEM]);
      },
    });
    const user = userEvent.setup();

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit onClose={() => {}} />);

    // 최초 로드가 실패했다는 것부터 확인한다 — 이게 없으면 아래 "사라짐" 단언이
    // 애초에 아무것도 검증하지 않는 헛단언이 된다.
    await screen.findByText('공개 API 키 목록 조회 실패 — 키 목록을 불러오지 못했습니다.');

    await user.click(screen.getByRole('button', { name: '다시 시도' }));

    // GM 감사 노트가 지적했던 버그: 새로고침이 성공한 뒤에도 이전 오류 문구가
    // 화면에 그대로 남아 있던 문제. 현재 코드는 `loadPublicKeys` 시작 시
    // `patchKeyState({ message: null, error: null })`로 그 즉시 지운다.
    await waitFor(() => {
      expect(
        screen.queryByText('공개 API 키 목록 조회 실패 — 키 목록을 불러오지 못했습니다.')
      ).not.toBeInTheDocument();
    });
    expect(await screen.findByText('테스트 키')).toBeInTheDocument();
  });

  it('로그인 기록 조회가 실패하면 그 섹션에 InlineError가 뜬다', async () => {
    routeApiJson({
      auditEvents: () =>
        Promise.reject(
          new ApiError(503, JSON.stringify({ detail: '감사 로그 저장소에 연결할 수 없습니다.' }), null)
        ),
    });

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit onClose={() => {}} />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('로그인 기록 조회 실패 — 감사 로그 저장소에 연결할 수 없습니다.');
  });

  it('비밀번호 변경이 실패하면 (HumanError 객체가 아니라) title+hint 문자열이 렌더된다', async () => {
    routeApiJson({});
    mockedPostJson.mockRejectedValue(new Error('일시적인 오류입니다.'));
    const user = userEvent.setup();

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit onClose={() => {}} />);

    // 최초 로드가 끝난 상태에서 시작한다 — 로드 중 상태 갱신과 입력이 섞이지 않게 한다.
    await screen.findByText('발급한 공개 API 키가 없습니다.');

    await user.type(screen.getByLabelText('현재 비밀번호'), 'old-password-1');
    await user.type(screen.getByLabelText(/새 비밀번호 \(\d+자 이상\)/), 'new-password-123');
    await user.type(screen.getByLabelText('새 비밀번호 확인'), 'new-password-123');

    const submit = screen.getByRole('button', { name: '비밀번호 변경' });
    await waitFor(() => expect(submit).toBeEnabled());
    await user.click(submit);

    // 공통 SettingsSection 저장 막대의 오류 안내(role=alert)에 title+hint 문자열로 들어간다.
    const message = await screen.findByText(
      '비밀번호 변경 실패 관리도구가 서버에 연결하지 못했을 수 있습니다. 네트워크와 백엔드 상태를 확인하세요.'
    );
    expect(message).toHaveAttribute('role', 'alert');
    expect(message).toHaveAttribute('data-slot', 'settings-notice');
    expect(message).not.toHaveTextContent('[object Object]');
  });

  it('비밀번호 변경은 재구축 가드 조회·승인 입력 없이 두 필드만 보낸다 (ADR-51 B3)', async () => {
    routeApiJson({});
    mockedPostJson.mockResolvedValue({ ok: true });
    const user = userEvent.setup();

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit onClose={() => {}} />);
    await screen.findByText('발급한 공개 API 키가 없습니다.');

    const currentPassword = screen.getByLabelText('현재 비밀번호');
    await user.type(currentPassword, 'old-password-1');
    expect(screen.getByLabelText('현재 비밀번호')).toBe(currentPassword);
    expect(currentPassword).toHaveFocus();
    await user.type(screen.getByLabelText(/새 비밀번호 \(\d+자 이상\)/), 'new-password-123');
    const confirmation = screen.getByLabelText('새 비밀번호 확인');
    await user.type(confirmation, 'new-password-123');
    expect(screen.getByLabelText('새 비밀번호 확인')).toBe(confirmation);
    expect(confirmation).toHaveFocus();
    expect(confirmation).toHaveValue('new-password-123');
    await user.click(screen.getByRole('button', { name: '비밀번호 변경' }));

    await screen.findByText(/비밀번호를 변경했습니다/);
    // backend가 지운 필드(`acknowledge_pinned_rebuild_invalidation`)를 보내지 않는다.
    expect(mockedPostJson).toHaveBeenCalledWith('/api/v1/admin/password', {
      current_password: 'old-password-1',
      new_password: 'new-password-123',
    });
    // backend가 지운 route를 부르지 않는다.
    const calledPaths = mockedApiJson.mock.calls.map(([path]) => String(path));
    expect(calledPaths).not.toContain('/api/v1/admin/password/preflight');
  });

  it('버튼을 누른 경우에만 Docker 연결을 점검한다', async () => {
    routeApiJson({});
    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit onClose={() => {}} />);
    const path = '/api/v1/admin/api-checks/docker';
    expect(mockedApiJson.mock.calls.some(([url]) => url === path)).toBe(false);
    mockedApiJson.mockResolvedValueOnce({ id: 'docker', status: 'ok', elapsed_ms: 4 });
    await userEvent.click(screen.getByRole('button', { name: 'Docker 데몬 점검' }));
    expect(mockedApiJson).toHaveBeenCalledWith(path, { method: 'POST', signal: expect.any(AbortSignal) });
    expect(await screen.findByText('정상 · 4 ms')).toBeInTheDocument();
  });

  it('같은 관리자도 새 세션에서 입력과 점검을 초기화하고 세션이 없으면 닫는다', async () => {
    routeApiJson({});
    const panel = (sessionKey: string | null) =>
      <AdminSettingsPanel sessionKey={sessionKey} canEdit onClose={() => {}} />;
    const { rerender } = renderWithQueryClient(panel('first'));
    await screen.findByText('발급한 공개 API 키가 없습니다.');
    await userEvent.type(screen.getByLabelText('현재 비밀번호'), 'fixture');
    mockedApiJson.mockResolvedValueOnce({ id: 'docker', status: 'ok', elapsed_ms: 4 });
    await userEvent.click(screen.getByRole('button', { name: 'Docker 데몬 점검' }));
    await screen.findByText('정상 · 4 ms');
    rerender(panel('first'));
    expect(screen.getByLabelText('현재 비밀번호')).toHaveValue('fixture');
    rerender(panel('second'));
    expect(screen.getByLabelText('현재 비밀번호')).toHaveValue('');
    expect(screen.getByText('점검 전')).toBeInTheDocument();
    rerender(panel(null));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('admin이 아니면 로그인 기록을 부르지 않고 키 발급·비밀번호 변경 입력을 막는다', async () => {
    routeApiJson({ publicKeys: () => Promise.resolve([KEY_ITEM]) });

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit={false} onClose={() => {}} />);
    expect(screen.queryByRole('button', { name: 'Docker 데몬 점검' })).toBeNull();

    expect(await screen.findByText('테스트 키')).toBeInTheDocument();
    expect(screen.getByText('관리자만 볼 수 있습니다.')).toBeInTheDocument();
    expect(screen.getByText('관리자만 변경할 수 있습니다.')).toBeInTheDocument();
    expect(screen.queryByLabelText('현재 비밀번호')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /키 폐기$/ })).not.toBeInTheDocument();
    const calledPaths = mockedApiJson.mock.calls.map(([path]) => String(path));
    expect(calledPaths.some((path) => path.startsWith('/api/v1/admin/login-audit-events'))).toBe(false);
  });
});

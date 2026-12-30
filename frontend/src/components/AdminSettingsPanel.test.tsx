import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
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

import { apiJson, deleteJson, postJson } from '@/lib/api';

const mockedApiJson = vi.mocked(apiJson);
const mockedPostJson = vi.mocked(postJson);

const KEY_ITEM: PublicApiKeySummary = {
  public_api_key_id: 'k1',
  label: '테스트 키',
  key_hint: 'ab12',
  state: 'active',
  created_at: '2026-08-01T00:00:00Z',
};

const LOGIN: LoginAuditEvent = {
  audit_event_id: 'a1',
  event_type: 'login',
  occurred_at: '2026-08-01T00:00:00.123456Z',
  outcome: 'succeeded',
  attempted_username: 'fixture-user',
  client_ip_hash: '0123456789hidden',
  user_agent_hash: 'abcdefghijhidden',
  session_id_hash: 'hidden-session',
  detail: { value: 'hidden-detail' },
};

/** 공개 키/로그인 기록 두 GET을 각자 지정된 결과로 흘려보내는 기본 라우터. 개별
 * 테스트가 특정 경로만 override한다. */
function unknownKey() {
  return new ApiError(503, JSON.stringify({ detail: {
    code: 'API_KEY_STATE_UNKNOWN',
    message: '키 변경 결과를 확인할 수 없습니다.',
  } }));
}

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
    if (p === '/api/v1/admin/api-checks/docker') {
      return Promise.resolve({ id: 'docker', status: 'ok', elapsed_ms: 4 });
    }
    return Promise.reject(new Error(`unexpected path: ${p}`));
  });
}

describe('AdminSettingsPanel — 오류 표시 분기', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    window.sessionStorage.removeItem('manager.public-key-review');
    vi.resetAllMocks();
  });

  it('공개 API 키 목록 새로고침이 성공하면 이전 실패 메시지를 지운다', async () => {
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

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);

    // 최초 로드가 실패했다는 것부터 확인한다 — 이게 없으면 아래 "사라짐" 단언이
    // 애초에 아무것도 검증하지 않는 헛단언이 된다.
    await screen.findByText('공개 API 키 목록 조회 실패 — 키 목록을 불러오지 못했습니다.');

    await user.click(screen.getByRole('button', { name: '다시 시도' }));

    // GM 감사 노트가 지적했던 버그: 새로고침이 성공한 뒤에도 이전 오류 문구가
    // 화면에 그대로 남아 있던 문제. 공통 조회도 재시도 시 이전 오류를 지워야 한다.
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

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('로그인 기록 조회 실패 — 감사 로그 저장소에 연결할 수 없습니다.');
  });

  it('비밀번호 변경이 실패하면 (HumanError 객체가 아니라) title+hint 문자열이 렌더된다', async () => {
    routeApiJson({});
    mockedPostJson.mockRejectedValueOnce(new Error('일시적인 오류입니다.'));
    const user = userEvent.setup();

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);

    // 최초 로드가 끝난 상태에서 시작한다 — 로드 중 상태 갱신과 입력이 섞이지 않게 한다.
    await screen.findByText('발급한 공개 API 키가 없습니다.');

    await user.type(screen.getByLabelText('현재 비밀번호'), 'old-password-1');
    await user.type(screen.getByLabelText(/새 비밀번호 \(\d+자 이상\)/), 'new-password-123');
    await user.type(screen.getByLabelText('새 비밀번호 확인'), 'new-password-123');

    const submit = screen.getByRole('button', { name: '비밀번호 변경' });
    await waitFor(() => expect(submit).toBeEnabled());
    await user.click(submit);

    // 공통 SettingsSection 저장 막대의 오류 안내(role=alert)에 title+hint 문자열로 들어간다.
    const message = (await screen.findByText(
      '비밀번호 변경 실패 관리도구가 서버에 연결하지 못했을 수 있습니다. 네트워크와 백엔드 상태를 확인하세요.'
    )).closest('[role="alert"]');
    expect(message).toHaveAttribute('data-slot', 'settings-notice');
    expect(message).not.toHaveTextContent('[object Object]');

    // 다시 그리기 전에 두 번 제출해도 한 번만 보내고, 실패 안내에는 요청 번호가 붙는다.
    mockedPostJson.mockRejectedValue(new ApiError(503, JSON.stringify({ detail: '저장 실패' }), 'req-password-1'));
    await waitFor(() => expect(submit).toBeEnabled());
    const form = screen.getByLabelText('현재 비밀번호').closest('form')!;
    act(() => { fireEvent.submit(form); fireEvent.submit(form); });
    expect(await screen.findByText(/req-password-1/)).toBeInTheDocument();
    expect(mockedPostJson).toHaveBeenCalledTimes(2);
  });

  it('비밀번호 변경은 재구축 가드 조회·승인 입력 없이 두 필드만 보낸다 (ADR-51 B3)', async () => {
    routeApiJson({});
    mockedPostJson.mockResolvedValue({ ok: true });
    const user = userEvent.setup();

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);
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

  it('공통 감사 표에 KST와 해시 앞 10자만 표시하고 재조회 실패에도 직전 기록을 유지한다', async () => {
    const read = vi.fn().mockResolvedValueOnce([
      LOGIN,
      { ...LOGIN, audit_event_id: 'a2', occurred_at: '2026-08-01T11:00:00+09:00', attempted_username: 'second' },
    ])
      .mockRejectedValueOnce(new ApiError(503, 'unavailable', 'fixture-request'))
      .mockResolvedValueOnce([]);
    routeApiJson({ auditEvents: read });
    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);

    const table = await screen.findByRole('table', { name: '로그인 기록' });
    expect(table).toHaveTextContent('2026-08-01 09:00:00');
    expect(table).toHaveTextContent('2026-08-01 11:00:00');
    expect(table).toHaveTextContent('ip:0123456789 · ua:abcdefghij');
    expect(table.innerHTML).not.toContain('hidden-session');
    expect(table.innerHTML).not.toContain('hidden-detail');
    expect(table.innerHTML).not.toContain('6789hidden');
    await userEvent.click(screen.getByRole('button', { name: '새로고침' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('fixture-request');
    expect(screen.getByText('fixture-user')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '다시 시도' }));
    await screen.findByText('저장된 기록이 없습니다.');
    expect(screen.queryByText('fixture-user')).toBeNull();
  });

  it('관리·거부 행을 로그인 실패로 바꾸지 않고 서버가 준 순서로 모두 표시한다', async () => {
    routeApiJson({ auditEvents: async () => [
      { ...LOGIN, outcome: 'denied' },
      { ...LOGIN, audit_event_id: 'a2', event_type: 'admin_password' },
      { ...LOGIN, audit_event_id: 'a3', event_type: 'api_key', reason: 'created' },
      { ...LOGIN, audit_event_id: 'a4', event_type: 'logout' },
    ] });
    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);
    await screen.findByText('거부');
    const region = screen.getByRole('region', { name: '인증 및 공개 API 키' });
    expect(region).toHaveTextContent(/로그인 · fixture-user.*거부.*비밀번호 변경 · fixture-user.*API 키 · created.*로그아웃 · fixture-user/);
    expect(region).not.toHaveTextContent('hidden');
    expect(screen.queryByText('저장된 기록이 없습니다.')).toBeNull();
  });

  it('같은 세션 키의 권한 강등도 이전 조회를 취소하고 재승격 후 지연 응답과 입력을 폐기한다', async () => {
    let finish!: (events: LoginAuditEvent[]) => void;
    const pending = new Promise<LoginAuditEvent[]>((resolve) => { finish = resolve; });
    const read = vi.fn().mockReturnValueOnce(pending).mockResolvedValue([]);
    routeApiJson({ auditEvents: read });
    const panel = (admin: boolean) => <AdminSettingsPanel sessionKey="first" canEdit={admin} />;
    const { rerender } = renderWithQueryClient(panel(true));
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    const signal = mockedApiJson.mock.calls.find(([url]) => url.includes('login-audit-events'))?.[1]?.signal;
    await userEvent.type(screen.getByLabelText('현재 비밀번호'), 'fixture');
    rerender(panel(false));
    expect(signal?.aborted).toBe(true);
    expect(screen.queryByLabelText('현재 비밀번호')).toBeNull();
    rerender(panel(true));
    await screen.findByText('저장된 기록이 없습니다.');
    await act(async () => { finish([LOGIN]); await pending; });
    expect(screen.queryByText('fixture-user')).toBeNull();
    expect(screen.getByLabelText('현재 비밀번호')).toHaveValue('');
    expect(read).toHaveBeenCalledTimes(2);
  });

  it.each([
    ['이탈 → 503 → 재개', false, 'unknown'],
    ['이탈 → 재개 → 503', true, 'unknown'],
    ['Escape 유지 → 이탈 → 재개 → 발급 성공', true, 'created'],
    ['탭 저장 차단 중 이탈 → 통신 단절 → 재개', false, 'offline'],
    ['폐기 중 이탈 → 재개 → 503', true, 'revoke'],
  ] as const)('%s 시 결과 대조 전 같은 탭의 추가 변경을 막는다', async (_, reopenFirst, kind) => {
    const user = userEvent.setup();
    let finish!: () => void;
    const pending = new Promise<void>((resolve) => { finish = resolve; });
    const revoke = kind === 'revoke';
    if (kind === 'offline') {
      vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('저장 차단'); });
    }
    const send = revoke ? vi.mocked(deleteJson) : mockedPostJson;
    send.mockImplementationOnce(async () => {
      await pending;
      if (kind === 'offline') throw new TypeError('통신 단절');
      if (kind !== 'created') throw unknownKey();
      return { item: KEY_ITEM, key: 'synthetic-only' };
    });
    const keys = vi.fn().mockResolvedValue(revoke ? [KEY_ITEM] : []);
    const audit = vi.fn().mockResolvedValue([]);
    routeApiJson({ publicKeys: keys, auditEvents: audit });
    function Settings() {
      const [open, setOpen] = useState(true);
      return open ? (
        <>
          <button onClick={() => setOpen(false)}>홈으로</button>
          <AdminSettingsPanel sessionKey="first" canEdit />
        </>
      )
        : <button onClick={() => setOpen(true)}>설정 다시 열기</button>;
    }
    renderWithQueryClient(<Settings />);
    const button = (name: string) => screen.getByRole('button', { name });
    const confirm = '목록과 감사 기록을 확인했습니다';
    await screen.findByText('저장된 기록이 없습니다.');
    if (kind === 'offline') {
      expect(button('랜덤 키 생성')).toBeDisabled();
      expect(send).not.toHaveBeenCalled();
      await user.click(await screen.findByRole('button', { name: confirm }));
    }
    if (revoke) {
      await user.click(await screen.findByRole('button', { name: '테스트 키 키 폐기' }));
      await user.click(button('폐기'));
    } else {
      await user.click(button('랜덤 키 생성'));
    }
    expect(send).toHaveBeenCalledTimes(1);
    if (kind === 'created') {
      await user.keyboard('{Escape}');
      expect(screen.getByRole('heading', { name: '인증 및 공개 API 키' })).toBeVisible();
    }
    await user.click(button('홈으로'));
    expect(screen.queryByText('인증 및 공개 API 키')).toBeNull();
    if (reopenFirst) {
      await user.click(button('설정 다시 열기'));
      await screen.findByText('저장된 기록이 없습니다.');
      expect(button('랜덤 키 생성')).toBeDisabled();
      expect(screen.queryByRole('button', { name: confirm })).toBeNull();
      await user.click(button('랜덤 키 생성'));
    }
    keys.mockResolvedValue([revoke ? { ...KEY_ITEM, state: 'revoked' } : KEY_ITEM]);
    await act(async () => { finish(); await pending; });
    if (!reopenFirst) await user.click(button('설정 다시 열기'));
    await screen.findByText(revoke ? '폐기됨' : '테스트 키');
    expect(screen.queryByText('synthetic-only')).toBeNull();
    expect(screen.getByText(/원문을 받지 못한 새 키/)).toBeInTheDocument();
    expect(button('랜덤 키 생성')).toBeDisabled();
    await user.click(button('랜덤 키 생성'));
    expect(mockedPostJson).toHaveBeenCalledTimes(revoke ? 0 : 1);
    expect(deleteJson).toHaveBeenCalledTimes(revoke ? 1 : 0);
    expect(keys).toHaveBeenCalledTimes(reopenFirst ? 3 : 2);
    expect(audit).toHaveBeenCalledTimes(reopenFirst ? 3 : 2);
    await user.click(await screen.findByRole('button', { name: confirm }));
    expect(button('랜덤 키 생성')).toBeEnabled();
  });

  it('발급 결과 미확정이면 이전 목록을 버리고 사용자가 새 목록과 감사를 확인할 때까지 변경을 막는다', async () => {
    const user = userEvent.setup();
    let finish!: (items: PublicApiKeySummary[]) => void;
    const delayed = new Promise<PublicApiKeySummary[]>((resolve) => { finish = resolve; });
    const keys = vi.fn().mockResolvedValueOnce([]).mockReturnValueOnce(delayed).mockResolvedValue([KEY_ITEM]);
    const audit = vi.fn().mockResolvedValue([]);
    routeApiJson({ publicKeys: keys, auditEvents: audit });
    mockedPostJson.mockRejectedValueOnce(unknownKey());
    const panel = <AdminSettingsPanel sessionKey="first" canEdit />;
    const { unmount } = renderWithQueryClient(panel);
    await screen.findByText('발급한 공개 API 키가 없습니다.');
    await user.click(screen.getByRole('button', { name: '랜덤 키 생성' }));
    await screen.findByText(/키 변경 결과를 확인할 수 없습니다/);
    await waitFor(() => expect(keys).toHaveBeenCalledTimes(2));
    expect(audit).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/만들지 못했습니다. 다시 시도/)).toBeNull();
    expect(screen.queryByRole('button', { name: '목록과 감사 기록을 확인했습니다' })).toBeNull();
    await user.click(screen.getByRole('button', { name: '랜덤 키 생성' }));
    expect(mockedPostJson).toHaveBeenCalledTimes(1);
    await act(async () => { finish([KEY_ITEM]); await delayed; });
    await screen.findByText('테스트 키');
    expect(screen.getByText(/원문을 받지 못한 새 키/)).toBeInTheDocument();
    unmount();
    renderWithQueryClient(panel);
    await screen.findByText('테스트 키');
    await user.click(screen.getByRole('button', { name: '랜덤 키 생성' }));
    expect(mockedPostJson).toHaveBeenCalledTimes(1);
    await user.click(await screen.findByRole('button', { name: '목록과 감사 기록을 확인했습니다' }));
    expect(screen.getByRole('button', { name: '테스트 키 키 폐기' })).toBeEnabled();
    expect(screen.getByRole('button', { name: '랜덤 키 생성' })).toBeEnabled();
  });

  it('발급 실패가 확정되면 재시도할 수 있고 성공 후 확인 표시가 남지 않는다', async () => {
    routeApiJson({});
    const user = userEvent.setup();
    mockedPostJson
      .mockRejectedValueOnce(new ApiError(500, JSON.stringify({ detail: {
        code: 'API_KEY_WRITE_FAILED', message: '키를 저장할 수 없습니다.',
      } })))
      .mockResolvedValueOnce({ item: KEY_ITEM, key: 'synthetic-only' });
    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);
    await screen.findByText('발급한 공개 API 키가 없습니다.');
    const create = () => screen.getByRole('button', { name: '랜덤 키 생성' });
    await user.click(create());
    await screen.findByText(/만들지 못했습니다. 다시 시도/);
    expect(mockedPostJson).toHaveBeenCalledTimes(1);
    expect(create()).toBeEnabled();
    await user.click(create());
    await screen.findByText('synthetic-only');
    expect(mockedPostJson).toHaveBeenCalledTimes(2);
    expect(window.sessionStorage.getItem('manager.public-key-review')).toBeNull();
  });

  it('폐기 결과 미확정 후 조회가 실패하면 변경을 차단하고 재조회로만 복구한다', async () => {
    const user = userEvent.setup();
    const keys = vi.fn().mockResolvedValueOnce([KEY_ITEM])
      .mockRejectedValueOnce(new ApiError(500, ''))
      .mockResolvedValue([{ ...KEY_ITEM, state: 'revoked' }]);
    const audit = vi.fn().mockResolvedValue([]);
    routeApiJson({ publicKeys: keys, auditEvents: audit });
    vi.mocked(deleteJson).mockRejectedValueOnce(unknownKey());
    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);
    await user.click(await screen.findByRole('button', { name: '테스트 키 키 폐기' }));
    await user.click(screen.getByRole('button', { name: '폐기' }));
    await screen.findByText(/키 변경 결과를 확인할 수 없습니다/);
    expect(screen.queryByText(/폐기하지 못했습니다. 다시 시도/)).toBeNull();
    await user.click(await screen.findByRole('button', { name: '다시 시도' }));
    await screen.findByText('폐기됨');
    expect(audit).toHaveBeenCalledTimes(2);
    expect(keys).toHaveBeenCalledTimes(3);
    expect(deleteJson).toHaveBeenCalledTimes(1);
    expect(mockedPostJson).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: '목록과 감사 기록을 확인했습니다' }));
    expect(screen.queryByRole('button', { name: '테스트 키 키 폐기' })).toBeNull();
  });

  it('발급 전 시작한 목록이 늦게 도착해도 발급 행을 유지하고 세션 변경 시 원문을 지운다', async () => {
    let finish!: (items: PublicApiKeySummary[]) => void;
    const pending = new Promise<PublicApiKeySummary[]>((resolve) => { finish = resolve; });
    routeApiJson({ publicKeys: vi.fn().mockReturnValueOnce(pending).mockResolvedValue([]) });
    mockedPostJson.mockResolvedValue({ key: 'synthetic-only', item: {
      ...KEY_ITEM, created_at: '2026-08-01T23:00:00.123456Z',
    } });
    const panel = (key: string) => <AdminSettingsPanel sessionKey={key} canEdit />;
    const { rerender } = renderWithQueryClient(panel('first'));
    await screen.findByText('저장된 기록이 없습니다.');
    await userEvent.click(screen.getByRole('button', { name: '랜덤 키 생성' }));
    await screen.findByText('테스트 키');
    await act(async () => {
      finish([{ ...KEY_ITEM, public_api_key_id: 'older', label: '기존 키' }]);
      await pending;
    });
    await screen.findByText('기존 키');
    expect(screen.getByText('테스트 키')).toBeInTheDocument();
    expect(screen.getByText('2026-08-02 08:00:00')).toBeInTheDocument();
    expect(screen.getByText('synthetic-only')).toBeInTheDocument();
    rerender(panel('second'));
    expect(screen.queryByText('synthetic-only')).toBeNull();
    expect(screen.queryByText('테스트 키')).toBeNull();
  });

  it('키 폐기는 확인 후 인코딩된 경로로 한 번만 요청하고 감사 기록을 갱신한다', async () => {
    const item = { ...KEY_ITEM, public_api_key_id: 'id/1' };
    const read = vi.fn().mockResolvedValue([]);
    routeApiJson({ publicKeys: async () => [item], auditEvents: read });
    vi.mocked(deleteJson).mockResolvedValue({ ...item, state: 'revoked', revoked_at: '2026-08-02T00:00:00Z' });
    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);
    await screen.findByText('저장된 기록이 없습니다.');
    await userEvent.click(await screen.findByRole('button', { name: '테스트 키 키 폐기' }));
    expect(deleteJson).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: '폐기' }));
    expect(deleteJson).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/public-api-keys/id%2F1');
    expect(await screen.findByText('폐기됨')).toBeInTheDocument();
    expect(screen.getByText('2026-08-02 09:00:00')).toBeInTheDocument();
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  });

  it('이전 관리자 세션의 지연 발급 완료가 새 세션에 키를 노출하거나 감사를 다시 조회하지 않는다', async () => {
    let finish!: () => void;
    const pending = new Promise<void>((resolve) => { finish = resolve; });
    mockedPostJson.mockImplementation(async () => {
      await pending;
      return { key: 'synthetic-only', item: KEY_ITEM };
    });
    const read = vi.fn().mockResolvedValue([]);
    routeApiJson({ auditEvents: read });
    const panel = (key: string) => <AdminSettingsPanel sessionKey={key} canEdit />;
    const { rerender } = renderWithQueryClient(panel('first'));
    await screen.findByText('저장된 기록이 없습니다.');
    await userEvent.click(screen.getByRole('button', { name: '랜덤 키 생성' }));
    expect(mockedPostJson).toHaveBeenCalledExactlyOnceWith('/api/v1/admin/public-api-keys', { label: null });
    rerender(panel('second'));
    await screen.findByText('저장된 기록이 없습니다.');
    expect(screen.getByRole('button', { name: '랜덤 키 생성' })).toBeDisabled();
    await act(async () => { finish(); await pending; });
    expect(screen.queryByText('synthetic-only')).toBeNull();
    expect(screen.queryByText('테스트 키')).toBeNull();
    expect(read).toHaveBeenCalledTimes(2);
    const create = () => screen.getByRole('button', { name: '랜덤 키 생성' });
    await userEvent.click(create());
    expect(mockedPostJson).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole('button', { name: '키 목록과 감사 기록 다시 조회' }));
    await userEvent.click(await screen.findByRole('button', { name: '목록과 감사 기록을 확인했습니다' }));
    expect(read).toHaveBeenCalledTimes(3);
    expect(create()).toBeEnabled();
    expect(screen.queryByText('synthetic-only')).toBeNull();
  });

  it('버튼을 누른 경우에만 Docker 연결을 점검한다', async () => {
    routeApiJson({});
    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit />);
    const path = '/api/v1/admin/api-checks/docker';
    const jump = screen.getByRole('button', { name: '연결 검사' });
    jump.focus();
    await userEvent.keyboard('{Enter}');
    expect(screen.getByRole('region', { name: '연결 검사' })).toHaveFocus();
    expect(mockedApiJson.mock.calls.some(([url]) => url === path)).toBe(false);
    await userEvent.click(screen.getByRole('button', { name: 'Docker 데몬 점검' }));
    expect(mockedApiJson).toHaveBeenCalledWith(path, { method: 'POST', signal: expect.any(AbortSignal) });
    expect(await screen.findByText('정상 · 4 ms')).toBeInTheDocument();
  });

  it('같은 관리자도 새 세션에서 입력과 점검을 초기화하고 세션이 없으면 닫는다', async () => {
    routeApiJson({});
    const panel = (sessionKey: string | null) =>
      <AdminSettingsPanel sessionKey={sessionKey} canEdit />;
    const { rerender } = renderWithQueryClient(panel('first'));
    await screen.findByText('발급한 공개 API 키가 없습니다.');
    await userEvent.type(screen.getByLabelText('현재 비밀번호'), 'fixture');
    await userEvent.click(screen.getByRole('button', { name: 'Docker 데몬 점검' }));
    await screen.findByText('정상 · 4 ms');
    rerender(panel('first'));
    expect(screen.getByLabelText('현재 비밀번호')).toHaveValue('fixture');
    rerender(panel('second'));
    expect(screen.getByLabelText('현재 비밀번호')).toHaveValue('');
    expect(screen.getByText('점검 전')).toBeInTheDocument();
    rerender(panel(null));
    expect(screen.queryByRole('region', { name: '인증 및 공개 API 키' })).toBeNull();
  });

  it('admin이 아니면 로그인 기록을 부르지 않고 키 발급·비밀번호 변경 입력을 막는다', async () => {
    routeApiJson({ publicKeys: () => Promise.resolve([KEY_ITEM]) });

    renderWithQueryClient(<AdminSettingsPanel sessionKey="first" canEdit={false} />);
    expect(screen.queryByRole('button', { name: '연결 검사' })).toBeNull();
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

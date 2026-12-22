import { afterEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { cleanup, screen, waitFor } from '@testing-library/react';

import { renderWithQueryClient } from '@/test-utils';
import {
  ApiError,
  PinnedRebuildPreflight,
  RuntimePinsResponse,
  SourceStatusResponse,
} from '@/lib/api';
import SourceStatusPanel from './SourceStatusPanel';

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return {
    ...actual,
    apiJson: vi.fn(),
  };
});

import { apiJson } from '@/lib/api';

const mockedApiJson = vi.mocked(apiJson);

const SOURCE_STATUS_OK: SourceStatusResponse = {
  schema: 'v1',
  collected_at: '2026-08-01T00:00:00Z',
  cached: false,
  manager: {
    state: 'ok',
    human: { level: 'ok', text: '설치 확인됨', next_action: '' },
  },
  checkouts: [],
  running_images: [],
  contracts: [],
  environment: {
    state: 'ok',
    human: { level: 'ok', text: '문제 없음', next_action: '' },
    required_count: 0,
    missing: [],
    injected_at_rebuild: [],
    documented_but_unused: [],
  },
  summary: { level: 'ok', text: '지금 뭐가 돌고 있는지 전부 정상입니다', next_action: '' },
};

const RUNTIME_PINS_OK: RuntimePinsResponse = {
  status: 'ok',
  source: 'test',
  pins: null,
};

const REBUILD_PREFLIGHT_OK: PinnedRebuildPreflight = {
  schema: 'v1',
  collected_at: '2026-08-01T00:00:00Z',
  can_start: true,
  pinset_sha256: 'deadbeef',
  blockers: [],
  unverified: [],
  command: 'pinvi-pair rebuild-pinned --confirm',
  summary: { state: 'ok', text: '지금 실행해도 됩니다' },
};

/** 세 섹션(사전 점검/실행/설치 기록) 중 배포 준비도(`deployment-readiness`)만 에러를
 * 내고 나머지는 성공하는 상황을 만든다. 이 패널의 4개 `useQuery`는 서로 독립이라
 * (설계 주석 참고) 하나가 실패해도 나머지는 그대로 그려져야 한다. */
function mockApiJsonPartialFailure() {
  mockedApiJson.mockImplementation((path: string) => {
    if (path.includes('/deployment-readiness')) {
      return Promise.reject(
        new ApiError(500, JSON.stringify({ detail: '점검 서비스에 연결하지 못했습니다.' }), null)
      );
    }
    if (path === '/api/v1/source-status') {
      return Promise.resolve(SOURCE_STATUS_OK) as ReturnType<typeof apiJson>;
    }
    if (path === '/api/v1/runtime-pins') {
      return Promise.resolve(RUNTIME_PINS_OK) as ReturnType<typeof apiJson>;
    }
    if (path.includes('/pinned-rebuild/preflight')) {
      return Promise.resolve(REBUILD_PREFLIGHT_OK) as ReturnType<typeof apiJson>;
    }
    return Promise.reject(new Error(`unexpected path: ${path}`));
  });
}

describe('SourceStatusPanel — 오류 표시 분기', () => {
  afterEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it('배포 준비도 조회만 실패해도 그 섹션에만 InlineError가 뜨고 다른 두 섹션은 정상 렌더된다', async () => {
    mockApiJsonPartialFailure();

    renderWithQueryClient(<SourceStatusPanel onClose={() => {}} />);

    // 실패한 섹션: 사전 점검. humanizeError가 만드는 제목을 그대로 확인한다 —
    // ApiError.serverMessage가 상태 코드 문구보다 우선해야 한다(errors.ts 우선순위 계약).
    const readinessError = await screen.findByText(
      '사전 점검 결과 조회 실패 — 점검 서비스에 연결하지 못했습니다.'
    );
    expect(readinessError).toBeInTheDocument();

    // 성공한 두 섹션은 그대로 그려진다.
    await waitFor(() => {
      expect(screen.getByText('지금 실행해도 됩니다')).toBeInTheDocument();
    });
    expect(screen.getByText('지금 뭐가 돌고 있는지 전부 정상입니다')).toBeInTheDocument();
    expect(screen.getByText('설치된 Manager 버전')).toBeInTheDocument();

    // 알림(role="alert")은 실패한 섹션 하나뿐이다 — 다른 두 섹션까지 오류로 오염되지 않았다.
    expect(screen.getAllByRole('alert')).toHaveLength(1);

    await userEvent.click(screen.getByRole('button', { name: '새로고침' }));
    expect(mockedApiJson).toHaveBeenCalledWith('/api/v1/deployment-readiness?refresh=true');
    expect(mockedApiJson).toHaveBeenCalledWith('/api/v1/pinned-rebuild/preflight?refresh=true');
  });

  it('사전 점검 섹션이 실패해도 재구축 실행 섹션의 blockers/command는 그대로 보인다', async () => {
    mockApiJsonPartialFailure();

    renderWithQueryClient(<SourceStatusPanel onClose={() => {}} />);

    await screen.findByText('사전 점검 결과 조회 실패 — 점검 서비스에 연결하지 못했습니다.');

    expect(screen.getByText('pinvi-pair rebuild-pinned --confirm')).toBeInTheDocument();
  });

  it('비밀번호 변경 기능은 앱마다 상태와 로그인 방식, 할 일을 따로 보인다', async () => {
    const row = { app: 'map', title: 'Map', login: 'hash', login_text: '해시로 확인' };
    mockedApiJson.mockImplementation((path: string) => {
      if (path.includes('/deployment-readiness')) {
        return Promise.resolve({
          schema: 'v1',
          generated_at: '2026-12-22T00:00:00Z',
          cached: false,
          cache_age_seconds: 0,
          summary: { state: 'ok', text: '문제 없습니다', blocking_count: 0, warn_count: 1, unknown_count: 0 },
          checks: [
            {
              id: 'ui_password_rotation',
              state: 'warn',
              label_ko: '관리 화면 비밀번호 변경',
              detail: '앱 꺼짐(기본값) 1, 저장소 미구성 1, 다른 서버 1',
              source: 'docker_cli',
              evidence: {
                apps: [
                  { ...row, rotation: 'off', rotation_text: '꺼짐(기본값)', action: 'prepare map부터 한다.' },
                  {
                    ...row,
                    app: 'concierge',
                    title: 'Concierge',
                    rotation: 'misconfigured',
                    rotation_text: '저장소 미구성',
                    login_text: '변경 저장소로 확인',
                    action: '백업에서 복구한다.',
                  },
                  {
                    ...row,
                    app: 'weather',
                    title: 'Weather',
                    rotation: 'other_host',
                    rotation_text: '다른 서버',
                    login_text: '확인 불가',
                    action: 'odroid에서 확인한다.',
                  },
                  { app: '모르는 모양' },
                ],
              },
            },
          ],
          unavailable_checks: [],
        }) as ReturnType<typeof apiJson>;
      }
      if (path === '/api/v1/source-status') {
        return Promise.resolve(SOURCE_STATUS_OK) as ReturnType<typeof apiJson>;
      }
      if (path === '/api/v1/runtime-pins') {
        return Promise.resolve(RUNTIME_PINS_OK) as ReturnType<typeof apiJson>;
      }
      return Promise.resolve(REBUILD_PREFLIGHT_OK) as ReturnType<typeof apiJson>;
    });
    renderWithQueryClient(<SourceStatusPanel onClose={() => {}} />);

    const concierge = (await screen.findByText('Concierge')).closest('li');
    expect(concierge).toHaveTextContent('저장소 미구성');
    expect(concierge).toHaveTextContent('로그인: 변경 저장소로 확인');
    expect(concierge).toHaveTextContent('백업에서 복구한다.');
    expect(screen.getByText('Map').closest('li')).toHaveTextContent('로그인: 해시로 확인');
    // 다른 서버의 앱은 로그인 방식을 모른다. "확인 불가"로 겁주지 않는다.
    expect(screen.getByText('Weather').closest('li')).not.toHaveTextContent('로그인:');
    expect(screen.queryByText('모르는 모양')).toBeNull();
  });
});

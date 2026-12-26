import { describe, expect, it } from 'vitest';

import { ApiError } from './api';
import { humanizeError } from './errors';

/** admin.py/auth.py의 bare-string HTTPException(detail="TOKEN")을 구조화된
 * { code, message } 봉투로 바꾼 수정의 프런트 쪽 짝이다.
 *
 * parseErrorBody(api.ts)는 detail이 객체일 때만 code를 뽑아내므로, 여기서 만드는
 * ApiError는 실제 백엔드가 보내는 형태(JSON 문자열 본문의 detail 객체)를 그대로
 * 흉내 낸다 — CODE_MESSAGES 조회가 raw 토큰이 아니라 실제로 이 두 신규 키에서
 * 사람이 읽을 수 있는 문구를 돌려주는지 확인한다. */
function apiErrorWithCode(status: number, code: string, message: string): ApiError {
  const raw = JSON.stringify({ detail: { code, message } });
  return new ApiError(status, raw);
}

describe('humanizeError — CODE_MESSAGES 신규 항목', () => {
  it('PUBLIC_API_KEY_NOT_FOUND은 raw 토큰이 아니라 사람이 읽을 수 있는 문구를 돌려준다', () => {
    const error = apiErrorWithCode(404, 'PUBLIC_API_KEY_NOT_FOUND', '해당 공개 API 키를 찾을 수 없습니다.');

    const result = humanizeError(error, '키 삭제');

    expect(result.title).not.toContain('PUBLIC_API_KEY_NOT_FOUND');
    expect(result.title).toContain('그 공개 API 키가 이미 없습니다.');
    expect(result.hint).not.toBe('');
  });

  it('RATE_LIMITED은 raw 토큰이 아니라 사람이 읽을 수 있는 문구를 돌려준다', () => {
    const error = apiErrorWithCode(429, 'RATE_LIMITED', '로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.');

    const result = humanizeError(error, '로그인');

    expect(result.title).not.toContain('RATE_LIMITED');
    expect(result.title).toContain('요청이 너무 많아 잠시 차단됐습니다.');
    expect(result.hint).not.toBe('');
  });

  it('MANAGER_MUTATION_ACTIVE는 409 일반 문구가 아니라 "끝난 뒤 다시 시도" 안내를 돌려준다', () => {
    const error = apiErrorWithCode(
      409,
      'MANAGER_MUTATION_ACTIVE',
      'another Manager mutation is already active; nothing was changed',
    );

    const result = humanizeError(error, '컨테이너 재시작');

    expect(result.title).not.toContain('MANAGER_MUTATION_ACTIVE');
    expect(result.title).toBe('컨테이너 재시작 실패 — 다른 관리 작업이 진행 중입니다.');
    expect(result.hint).toContain('아무것도 바뀌지 않았습니다');
    expect(result.hint).toContain('끝난 뒤 다시 시도하세요.');
  });
});

describe('humanizeError — INVALID_CREDENTIALS 문맥 충돌 회귀', () => {
  /** 같은 코드가 두 폼에서 나온다: 비밀번호 변경("현재 비밀번호" 입력칸이 있음)과
   * 일반 로그인(그런 칸이 없음). byCode 매핑이 서버 메시지보다 우선이므로, 문구가
   * "현재 비밀번호"에 고정돼 있으면 로그인 실패에서도 그 문구가 뜬다 — 로그인 폼에는
   * "현재 비밀번호"라는 개념 자체가 없으므로 이는 사용자에게 혼란을 준다. */
  it('로그인 실패(서버 메시지는 "아이디 또는 비밀번호")에도 "현재 비밀번호" 문구를 보여주지 않는다', () => {
    const error = apiErrorWithCode(401, 'INVALID_CREDENTIALS', '아이디 또는 비밀번호가 올바르지 않습니다.');

    const result = humanizeError(error, '로그인');

    expect(result.title).not.toContain('현재 비밀번호');
    expect(result.title).toContain('비밀번호가 일치하지 않습니다.');
  });

  it('비밀번호 변경 실패에서도 여전히 사람이 읽을 수 있는 문구를 돌려준다', () => {
    const error = apiErrorWithCode(401, 'INVALID_CREDENTIALS', '현재 비밀번호가 일치하지 않습니다.');

    const result = humanizeError(error, '비밀번호 변경');

    expect(result.title).not.toContain('INVALID_CREDENTIALS');
    expect(result.title).toContain('비밀번호가 일치하지 않습니다.');
  });
});

describe('humanizeError — Common createErrorHumanizer 위임', () => {
  it('Manager 상태 문구를 유지한다(Common 기본값이 덮지 않는다)', () => {
    const result = humanizeError(new ApiError(503, ''), '상태 조회');

    expect(result.title).toBe('상태 조회 실패 — 관리도구가 아직 준비되지 않았습니다.');
    expect(result.hint).toBe('필요한 환경변수가 설정되지 않았을 수 있습니다.');
  });

  it('Manager가 적지 않은 상태는 Common 기본 문구를 쓴다', () => {
    const result = humanizeError(new ApiError(502, ''), '상태 조회');

    expect(result.title).toBe('상태 조회 실패 — 서버가 뒤쪽 서비스의 응답을 받지 못했습니다.');
  });

  it('서버 메시지가 있는 401은 세션 만료 안내 대신 원문 확인 안내를 붙인다', () => {
    const error = new ApiError(401, JSON.stringify({ detail: '현재 비밀번호가 일치하지 않습니다.' }));

    const result = humanizeError(error, '비밀번호 변경');

    expect(result.title).toBe('비밀번호 변경 실패 — 현재 비밀번호가 일치하지 않습니다.');
    expect(result.hint).toBe('아래 원문을 확인하세요.');
  });

  it('응답이 아닌 예외는 관리도구 연결 안내를 쓰고 원문을 남긴다', () => {
    const result = humanizeError(new TypeError('Failed to fetch'), '목록 조회');

    expect(result.title).toBe('목록 조회 실패');
    expect(result.hint).toContain('관리도구가 서버에 연결하지 못했을 수 있습니다.');
    expect(result.raw).toBe('Failed to fetch');
  });

  it('복원 검증을 겹쳐 시작하면 서버의 영어 문구 대신 우리말 안내를 준다', () => {
    const result = humanizeError(apiErrorWithCode(409, 'DRILL_BUSY', 'a db_restore_drill job is already running for geo'), '복원 검증 시작');

    expect(`${result.title} ${result.hint}`).not.toMatch(/already running/);
    expect(result.title).toBe('복원 검증 시작 실패 — 지금은 복원 검증을 시작할 수 없습니다.');
  });

  it('요청 ID를 그대로 옮긴다', () => {
    const result = humanizeError(new ApiError(500, 'boom', 'req-123'), '저장');

    expect(result.requestId).toBe('req-123');
    expect(result.raw).toBe('boom');
  });
});

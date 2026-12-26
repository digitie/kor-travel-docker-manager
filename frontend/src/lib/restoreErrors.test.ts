import { describe, expect, it } from 'vitest';

import { ApiError } from './api';
import { restoreRejectedText } from './restoreErrors';

const RAW = 'tool: connection to "db.internal" failed';

describe('restoreRejectedText', () => {
  it('아는 코드는 정해 둔 글과 요청 번호를 준다', () => {
    const error = new ApiError(409, JSON.stringify({ detail: { code: 'RESTORE_BUSY', message: RAW } }), 'req-1');
    expect(restoreRejectedText(error)).toBe('지금은 복원을 시작할 수 없습니다. 이미 보낸 요청이거나, 동시에 도는 작업이 많거나, 관리도구가 종료 중일 수 있습니다. 진행 상태를 확인한 뒤 다시 시도하세요. (요청 번호 req-1)');
  });

  it.each([
    ['모르는 코드', 409, JSON.stringify({ detail: { code: 'NEW_CODE', message: RAW } })],
    ['객체에 기본으로 있는 이름', 409, JSON.stringify({ detail: { code: 'constructor', message: RAW } })],
    ['코드 없는 문구', 422, JSON.stringify({ detail: RAW })],
    ['JSON이 아닌 본문', 400, `<html>${RAW}</html>`],
  ])('%s에서도 서버 문구를 쓰지 않는다', (_name, status, body) => {
    expect(restoreRejectedText(new ApiError(status, body))).toMatch(/^서버가 복원을 시작하지 않았습니다\. .*요청 번호로 찾으세요\.$/);
  });

  it('코드가 없으면 로그인과 권한은 상태로 고른다', () => {
    expect(restoreRejectedText(new ApiError(401, RAW))).toContain('다시 로그인');
    expect(restoreRejectedText(new ApiError(403, RAW))).toContain('권한');
  });
});

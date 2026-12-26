import type { RestoreRun } from '@kor-travel/ui/backup-restore-model';
import { describe, expect, it } from 'vitest';

import { ApiError } from './api';
import { restoreRejectedText, withFixedPhaseText } from './restoreErrors';

const RAW = 'tool: connection to "db.internal" failed';

describe('restoreRejectedText', () => {
  it('아는 코드는 정해 둔 글과 요청 번호를 준다', () => {
    const error = new ApiError(409, JSON.stringify({ detail: { code: 'RESTORE_BUSY', message: RAW } }), 'req-1');
    expect(restoreRejectedText(error)).toBe('같은 역할의 복원이 이미 진행 중입니다. 끝난 뒤 다시 시도하세요. (요청 번호 req-1)');
  });

  it.each([
    ['모르는 코드', 409, JSON.stringify({ detail: { code: 'NEW_CODE', message: RAW } })],
    ['객체에 기본으로 있는 이름', 409, JSON.stringify({ detail: { code: 'constructor', message: RAW } })],
    ['코드 없는 문구', 422, JSON.stringify({ detail: RAW })],
    ['JSON이 아닌 본문', 400, `<html>${RAW}</html>`],
  ])('%s에서도 서버 문구를 쓰지 않는다', (_name, status, body) => {
    expect(restoreRejectedText(new ApiError(status, body))).toBe('서버가 복원을 시작하지 않았습니다.');
  });

  it('코드가 없으면 로그인과 권한은 상태로 고른다', () => {
    expect(restoreRejectedText(new ApiError(401, RAW))).toContain('다시 로그인');
    expect(restoreRejectedText(new ApiError(403, RAW))).toContain('권한');
  });
});

it('진행 단계는 실패한 단계에만 정해 둔 글을 보이고 코드는 남긴다', () => {
  const phase = { started_at: null, finished_at: null };
  const run = {
    phases: [
      { ...phase, name: 'preflight', status: 'done', code: null, message: '' },
      { ...phase, name: 'restoring', status: 'failed', code: 'SQL_FAILED', message: RAW },
      { ...phase, name: 'draining', status: 'failed', code: 'DRAIN_TIMEOUT', message: RAW },
    ],
  } as unknown as RestoreRun;
  expect(withFixedPhaseText(run).phases.map(({ code, message }) => [code, message])).toEqual([
    [null, ''],
    ['SQL_FAILED', '이 단계에서 실패했습니다. 자세한 내용은 서버의 실행 기록에서 확인하세요.'],
    ['DRAIN_TIMEOUT', 'DB 연결이 제한 시간 안에 비지 않았습니다.'],
  ]);
});

import type { RestoreRun } from '@kor-travel/ui/backup-restore-model';
import { withRequestId } from '@kor-travel/ui/request-id';

import { ApiError } from './api';

/** 복원 대화에 보일 글. 서버가 보낸 문구는 도구의 출력이 섞일 수 있어 쓰지 않고, 코드로 여기 적은 글만 고른다.
 * 코드는 `api/backup_restore.py`와 Common 백업 엔진이 소유한다. 여기 없는 코드에는 아래의 정해 둔 글을 쓴다. */
const RESTORE_MESSAGES = new Map<string, string>([
  ['RESTORE_BUSY', '같은 역할의 복원이 이미 진행 중입니다. 끝난 뒤 다시 시도하세요.'],
  ['ROLE_BUSY', '같은 역할의 다른 백업이나 복원이 진행 중입니다. 끝난 뒤 다시 시도하세요.'],
  ['INSTANCE_BUSY', '같은 DB 서버에서 다른 복원이나 검증이 진행 중입니다. 끝난 뒤 다시 시도하세요.'],
  ['PLAN_BLOCKED', '지금은 이 백업으로 복원할 수 없습니다. 계획의 점검 결과를 확인하세요.'],
  ['PLAN_CHANGED', '계획을 본 뒤 상태가 바뀌었습니다. 계획을 다시 조회하고 확인하세요.'],
  ['CONFIRM_MISMATCH', '확인 문구가 계획과 다릅니다.'],
  ['REASON_INVALID', '사유는 5자 이상 500자 이하로 적으세요.'],
  ['RUN_EXISTS', '이미 보낸 복원 요청입니다. 다시 실행하지 말고 진행 상태를 확인하세요.'],
  ['RUN_LATCHED', '앞선 복원의 확인이 끝나지 않아 막혀 있습니다. 관리자가 잠금을 해소해야 합니다.'],
  ['CHECKSUM_MISMATCH', '백업 파일이 만들 때와 다릅니다. 다른 백업을 고르세요.'],
  ['INSUFFICIENT_SPACE', '디스크 공간이 부족합니다.'],
  ['RESTORE_INCOMPLETE', '복원본에 빠진 테이블이 있어 교체하지 않았습니다.'],
  ['VALIDATION_FAILED', '복원본이 검증을 통과하지 못했습니다.'],
  ['DRAIN_FAILED', '쓰는 서비스를 멈추지 못했습니다.'],
  ['DRAIN_TIMEOUT', 'DB 연결이 제한 시간 안에 비지 않았습니다.'],
  ['UNDRAIN_FAILED', '멈춘 서비스를 다시 시작하지 못했습니다. 서비스 상태를 확인하세요.'],
  ['HTTP_401', '로그인이 끝났습니다. 다시 로그인한 뒤 시도하세요.'],
  ['HTTP_403', '허용되지 않은 요청입니다. 관리자(admin) 권한과 접속한 주소를 확인하세요.'],
  ['SMOKE_FAILED', '교체한 뒤 서비스 확인에 실패했습니다.'],
  ['WRITES_AFTER_SWAP', '교체한 뒤 서비스 확인에 실패했습니다. 그 사이 새로 쓴 내용이 있어 되돌리기 전에 확인해야 합니다.'],
]);
const REJECTED_FALLBACK = '서버가 복원을 시작하지 않았습니다.';
const PHASE_FALLBACK = '이 단계에서 실패했습니다. 자세한 내용은 서버의 실행 기록에서 확인하세요.';

/** 실행 거절의 문구. 요청 번호가 있으면 끝에 붙인다. */
export function restoreRejectedText(error: ApiError): string {
  const text = RESTORE_MESSAGES.get(error.code ?? '') ?? RESTORE_MESSAGES.get(`HTTP_${error.status}`) ?? REJECTED_FALLBACK;
  return withRequestId(text, error.requestId);
}

/** 실행 기록의 단계 문구를 정해 둔 글로 바꾼다. 코드와 상태는 그대로 둔다. 엔진은 실패한 단계에만 문구를 적는다. */
export function withFixedPhaseText(run: RestoreRun): RestoreRun {
  return {
    ...run,
    phases: run.phases.map((phase) => ({
      ...phase,
      message: phase.status === 'failed' ? RESTORE_MESSAGES.get(phase.code ?? '') ?? PHASE_FALLBACK : '',
    })),
  };
}

import { withRequestId } from '@kor-travel/ui/request-id';

import { ApiError } from './api';

/** 복원 실행이 거절됐을 때 대화에 보일 글. 서버가 보낸 문구는 쓰지 않고, 코드로 여기 적은 글만 고른다.
 * 시작한 뒤의 단계와 점검 항목은 서버가 화면에 보일 글만 보낸다(`services/backup_public_text.py`). 여기 없는 코드에는 아래의 정해 둔 글을 쓴다. */
const RESTORE_MESSAGES = new Map<string, string>([
  ['RESTORE_BUSY', '지금은 복원을 시작할 수 없습니다. 이미 보낸 요청이거나, 동시에 도는 작업이 많거나, 관리도구가 종료 중일 수 있습니다. 진행 상태를 확인한 뒤 다시 시도하세요.'],
  ['PLAN_BLOCKED', '지금은 이 백업으로 복원할 수 없습니다. 계획의 점검 결과를 확인하세요.'],
  ['CONFIG_INVALID', '백업 설정이 올바르지 않습니다.'],
  ['MANAGER_BACKUP_ERROR', '백업 설정을 확인하지 못했습니다. 자세한 원인은 서버 로그에서 요청 번호로 찾으세요.'],
  ['WRITER_NOT_LOCAL', '복원 동안 멈출 컨테이너가 이 서버의 것인지 확인하지 못했습니다.'],
  ['HTTP_401', '로그인이 끝났습니다. 다시 로그인한 뒤 시도하세요.'],
  ['HTTP_403', '허용되지 않은 요청입니다. 관리자(admin) 권한과 접속한 주소를 확인하세요.'],
]);
const REJECTED_FALLBACK = '서버가 복원을 시작하지 않았습니다. 자세한 원인은 서버 로그에서 요청 번호로 찾으세요.';

/** 실행 거절의 문구. 요청 번호가 있으면 끝에 붙인다. */
export function restoreRejectedText(error: ApiError): string {
  const text = RESTORE_MESSAGES.get(error.code ?? '') ?? RESTORE_MESSAGES.get(`HTTP_${error.status}`) ?? REJECTED_FALLBACK;
  return withRequestId(text, error.requestId);
}

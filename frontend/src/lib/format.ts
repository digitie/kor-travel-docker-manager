/** 화면 표시용 포맷터. 값을 바꾸지 않고 읽는 방식만 바꾼다.
 *
 * 바이트·시각 표기 규칙은 Common 운영 화면 정본(`@kor-travel/ui/ops`)을 그대로 쓴다 —
 * 바이트는 SI(1000) 단위, 값이 없으면 `—`; 시각은 실행 환경과 무관하게 KST다. */
import { formatBytes, formatKst } from '@kor-travel/ui/ops';

export { formatBytes, formatKst };

/** 차트 X축·툴팁용 시각. 파싱에 실패하면 **원문을 그대로** 돌려준다 — 표시 헬퍼가
 * 예외를 던지면 그 축 하나 때문에 화면 전체가 죽는다.
 *
 * 백엔드 metrics timestamp는 zone 표기 없는 UTC `"YYYY-MM-DD HH:MM:SS"`다. Common
 * `formatKst`는 offset 없는 문자열을 받지 않으므로(해석 환경에 따라 뜻이 달라진다)
 * 여기서 UTC임을 명시(`Z`)한 뒤 넘긴다. 여러 날에 걸친 창(24h·72h)은 시각만으로는
 * 반복 라벨이 되므로 `includeDate`로 `MM/DD`를 붙인다. */
export function formatTimestamp(
  timestampStr: string,
  options: { includeDate?: boolean } = {},
): string {
  if (!timestampStr) return '';
  const normalized = timestampStr.includes(' ') ? timestampStr.replace(' ', 'T') : timestampStr;
  const withZone = /([zZ]|[+-]\d\d:\d\d)$/.test(normalized) ? normalized : `${normalized}Z`;
  const kst = formatKst(withZone);
  if (kst === null) return timestampStr;
  const [date, time] = kst.split(' ');
  if (!options.includeDate) return time;
  const [, month, day] = date.split('-');
  return `${month}/${day} ${time}`;
}

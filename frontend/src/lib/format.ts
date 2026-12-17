/** 화면 표시용 포맷터. 값을 바꾸지 않고 읽는 방식만 바꾼다.
 *
 * 시각은 Common 운영 화면 정본(`@kor-travel/ui/ops` `formatKst`, 항상 KST)을 쓴다.
 * 바이트는 Common `formatBytes`(SI 1000 단위)를 쓰지 않는다 — Docker 메모리 한도
 * (`512m` = 512 MiB)와 백엔드 디스크 정리 용량이 2진(1024) 단위라 같은 화면에서
 * "GB"가 두 뜻이 된다. */
import { formatKst } from '@kor-travel/ui/ops';

export function formatBytes(bytes: number | undefined, decimals = 1): string {
  if (bytes === undefined || bytes === 0) return '0 B';
  const k = 1024;
  const dm = decimals < 0 ? 0 : decimals;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
}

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

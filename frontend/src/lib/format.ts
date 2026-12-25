/** 화면 표시용 포맷터. 값을 바꾸지 않고 읽는 방식만 바꾼다.
 *
 * 시각은 Common 운영 화면 정본(`@kor-travel/ui/ops` `formatKst`, 항상 KST)을 쓴다.
 * 바이트는 Common `formatBytes`의 2진(`base: 1024`) 모드를 쓴다 — Docker 메모리 한도
 * (`512m` = 512 MiB)와 백엔드 디스크 정리 용량이 2진 단위라, 단위 이름도 `KiB`·`MiB`·`GiB`로
 * 10진(`KB`·`MB`)과 구별한다. 값이 없으면 `—`(예전 `0 B`는 "0바이트"와 구별되지 않았다). */
import { formatBytes as formatCommonBytes, formatKst } from '@kor-travel/ui/ops';

export function formatBytes(bytes: number | null | undefined, digits = 1): string {
  return formatCommonBytes(bytes, { base: 1024, digits });
}

/** 차트 X축·툴팁용 시각. 파싱에 실패하면 **원문을 그대로** 돌려준다 — 표시 헬퍼가
 * 예외를 던지면 그 축 하나 때문에 화면 전체가 죽는다.
 *
 * 백엔드 시각에는 UTC 표시(`Z`)가 붙어 있다(Common openapi M7). 표시가 없으면 시간대를
 * 짐작하지 않고 원문을 보인다. 여러 날에 걸친 창(24h·72h)은 시각만으로는
 * 반복 라벨이 되므로 `includeDate`로 `MM/DD`를 붙인다. */
export function formatTimestamp(
  timestampStr: string,
  options: { includeDate?: boolean } = {},
): string {
  if (!timestampStr) return '';
  const kst = formatKst(timestampStr);
  if (kst === null) return timestampStr;
  const [date, time] = kst.split(' ');
  if (!options.includeDate) return time;
  const [, month, day] = date.split('-');
  return `${month}/${day} ${time}`;
}

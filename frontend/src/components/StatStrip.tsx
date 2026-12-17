'use client';

import type { ReactNode } from 'react';
import { createStatStrip } from '@kor-travel/ui/stat-strip';
import { HelpTip } from '@kor-travel/ui/help-tip';
import { createClassMerger } from '@kor-travel/ui/utils';

/** Common은 값에 `text-2xl`/`text-lg`를 붙인다. utilities 층이라 `.ops-stat__value`(30px)를
 * 덮어 KPI 숫자가 줄어든다 — 값 크기는 Manager 스타일시트가 정하므로 그 두 클래스만 뺀다. */
const SIZE_CLASSES = new Set(['text-2xl', 'text-lg']);
const cn = createClassMerger((names) =>
  names.split(/\s+/).filter((name) => name && !SIZE_CLASSES.has(name)).join(' '),
);

/** Common stat strip에 Manager의 `ops-stat*` 표현만 입힌다. 값·단위·로딩 규칙은 Common 것. */
const StatStrip = createStatStrip({
  Link: ({ href, className, children }: { href: string; className: string; children: ReactNode }) => (
    <a className={className} href={href}>
      {children}
    </a>
  ),
  HelpTip,
  cn,
  formatCount: (n) => (n === null ? '—' : n.toLocaleString('ko-KR')),
  dots: {
    success: 'ops-stat__dot bg-ok',
    warning: 'ops-stat__dot bg-warn',
    destructive: 'ops-stat__dot bg-danger',
    info: 'ops-stat__dot bg-info',
    neutral: 'ops-stat__dot bg-tertiary',
  },
  classes: {
    grid: 'ops-stat-strip',
    frame: 'ops-stat-strip--framed',
    item: 'ops-stat',
    title: 'ops-stat__label',
    label: 'min-w-0 truncate',
    link: 'ops-stat__link',
    value: 'ops-stat__value',
    loading: 'is-loading',
    number: 'min-w-0 truncate',
    unit: 'ops-stat__unit',
    caption: 'ops-stat__caption',
  },
});

export default StatStrip;
export type { StatStripItem, StatStripProps } from '@kor-travel/ui/stat-strip';

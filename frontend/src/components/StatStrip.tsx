'use client';

import type { ReactNode } from 'react';
import { createStatStrip } from '@kor-travel/ui/stat-strip';
import { HelpTip } from '@kor-travel/ui/help-tip';

/** Common stat strip에 Manager의 `ops-stat*` 표현만 입힌다. 값·단위·로딩 규칙은 Common 것. */
const StatStrip = createStatStrip({
  Link: ({ href, className, children }: { href: string; className: string; children: ReactNode }) => (
    <a className={className} href={href}>
      {children}
    </a>
  ),
  HelpTip,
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

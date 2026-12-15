'use client';

import { useState, type ComponentProps, type ReactNode } from 'react';
import { useDialogFocusReturn } from '@kor-travel/ui/dialog-focus-return';
import { Dialog, DialogContent, DialogTitle } from '@kor-travel/ui/primitives';

/** 운영 패널의 상태만 연결하고 포커스·Escape·portal은 공통 Radix에 맡긴다. */
export default function OpsDialog({ onClose, children, className, onOpenAutoFocus, onCloseAutoFocus, ...props }: ComponentProps<typeof DialogContent> & {
  onClose: () => void; children: ReactNode;
}) {
  // 설정·차트·로그의 닫기 버튼이 Radix 열림 이벤트보다 먼저 초점을 받을 수 있다.
  const [opener] = useState(() =>
    typeof document !== 'undefined' && document.activeElement instanceof HTMLElement
      ? document.activeElement : null);
  const focus = useDialogFocusReturn({
    finalFocus: () => opener,
    onOpenAutoFocus,
    onCloseAutoFocus,
    fallbackFocus: () => document.querySelector<HTMLElement>('main[tabindex]'),
  });
  const sizeClass = className?.match(/\bmax-w-([a-z0-9]+)\b/)?.[0];
  const panelClass = `${className?.replace(/\brelative\b/g, 'fixed') ?? ''} w-[calc(100%-2rem)] sm:w-full${sizeClass ? ` sm:${sizeClass}` : ''}`;
  return <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
    <DialogContent showCloseButton={false} {...props} aria-describedby={undefined}
      className={panelClass} {...focus}>
      <DialogTitle className="sr-only">{props['aria-label'] ?? '운영 도구'}</DialogTitle>
      {children}
    </DialogContent>
  </Dialog>;
}

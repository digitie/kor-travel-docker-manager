'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Button } from '@kor-travel/ui/button';
import { ControlledConfirm } from '@kor-travel/ui/confirm-dialog';
import { useDialogFocusReturn } from '@kor-travel/ui/dialog-focus-return';
import {
  AlertDialogCancel,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogTitle,
} from '@kor-travel/ui/alert-dialog';

/** 확인창 화면·닫기 처리는 Common `ControlledConfirm`을 쓴다.
 *
 * Common `ConfirmDialogProvider`(루트 하나, 뒤 요청이 앞 요청을 밀어냄)는 쓰지 않는다 —
 * Manager는 확인창이 그것을 연 패널에 묶여야 한다: 동시 요청은 거부하고, 패널이
 * 사라지거나 인증 관측이 끊기면(`enabled=false`) 대기 중 조작을 취소한다. */
export function useConfirm(enabled = true) {
  const [message, setMessage] = useState<string | null>(null);
  const focus = useDialogFocusReturn({
    fallbackFocus: () => document.querySelector<HTMLElement>('main[tabindex]'),
  });
  const pending = useRef<((accepted: boolean) => void) | null>(null);
  const finish = useCallback((accepted: boolean) => {
    const resolve = pending.current;
    pending.current = null;
    setMessage(null);
    resolve?.(accepted);
  }, []);
  useEffect(() => () => { pending.current?.(false); pending.current = null; }, []);
  useEffect(() => {
    if (enabled) return () => finish(false);
  }, [enabled, finish]);
  const confirm = useCallback((text: string) => {
    if (!enabled || pending.current) return Promise.resolve(false);
    return new Promise<boolean>((resolve) => { pending.current = resolve; setMessage(text); });
  }, [enabled]);
  const confirmation = (
    <ControlledConfirm open={message !== null} onCancel={() => finish(false)} {...focus}>
      <AlertDialogTitle>작업 확인</AlertDialogTitle>
      <AlertDialogDescription className="whitespace-pre-wrap">{message}</AlertDialogDescription>
      <AlertDialogFooter>
        <AlertDialogCancel size="sm" variant="outline">취소</AlertDialogCancel>
        <Button size="sm" type="button" onClick={() => finish(true)}>계속</Button>
      </AlertDialogFooter>
    </ControlledConfirm>
  );
  return { confirm, confirmation };
}

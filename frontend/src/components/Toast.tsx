'use client';

import { Button } from '@kor-travel/ui/button';
import { Toast } from '@kor-travel/toast';

import { useState } from 'react';
import { AlertTriangle, CheckCircle2, ChevronDown, X } from 'lucide-react';
import type { ToastItem } from '@/lib/toasts';

/** 성공은 스스로 사라져도 되지만 실패는 사람이 읽고 닫아야 한다. */
const SUCCESS_DURATION_MS = 6000;

function ToastCard({ item, onDismiss }: { item: ToastItem; onDismiss: () => void }) {
  const [showRaw, setShowRaw] = useState(false);
  const isError = item.tone === 'error';

  return (
    <Toast.Root
      className={`w-full max-w-md p-4 shadow-lg rounded-panel bg-card border ${
        isError ? 'border-danger' : 'border-line'
      }`}
      // 타이머·hover/포커스 중 일시정지·Escape·스와이프 닫기는 Radix(Common Toast)가 맡는다.
      duration={isError ? Number.POSITIVE_INFINITY : SUCCESS_DURATION_MS}
      onOpenChange={(open) => {
        if (!open) onDismiss();
      }}
      // 실패는 사람이 X로 닫을 때까지 남긴다 — 다른 창을 닫으려던 Escape가 실패 문구를 지우지 않게.
      onEscapeKeyDown={(event) => {
        if (isError) event.preventDefault();
      }}
      type={isError ? 'foreground' : 'background'}
    >
      <div className="flex items-start gap-3">
        {isError ? (
          <AlertTriangle aria-hidden="true" className="w-5 h-5 text-danger shrink-0 mt-0.5" />
        ) : (
          <CheckCircle2 aria-hidden="true" className="w-5 h-5 text-ok shrink-0 mt-0.5" />
        )}
        <div className="flex-1 min-w-0">
          <Toast.Title className="text-sm font-semibold text-strong">{item.title}</Toast.Title>
          {item.hint ? (
            <Toast.Description className="text-xs text-secondary mt-1">{item.hint}</Toast.Description>
          ) : null}
          {item.raw ? (
            <>
              <Button variant="ghost"
                aria-expanded={showRaw}
                // 스크린리더 알림 문구에서는 버튼 이름을 뺀다.
                data-radix-toast-announce-exclude=""
                className="text-xs text-secondary underline mt-2 inline-flex items-center gap-1"
                onClick={() => setShowRaw((value) => !value)}
                type="button"
              >
                <ChevronDown className={`w-3 h-3 ${showRaw ? 'rotate-180' : ''}`} />
                자세히
              </Button>
              {showRaw ? (
                // Radix Toast는 선택을 막고 끌기를 스와이프 닫기로 본다 — 원문은 고르고 복사할 수 있어야 한다.
                <pre
                  className="select-text text-kt-2xs bg-subtle rounded-card p-2 mt-2 overflow-x-auto whitespace-pre-wrap break-all"
                  data-radix-toast-announce-exclude=""
                  onPointerDown={(event) => event.stopPropagation()}
                >
                  {item.raw}
                </pre>
              ) : null}
            </>
          ) : null}
        </div>
        <Toast.Close asChild>
          <Button variant="ghost" aria-label="닫기" className="ops-icon-button shrink-0" type="button">
            <X className="w-4 h-4" />
          </Button>
        </Toast.Close>
      </div>
    </Toast.Root>
  );
}

/** 알림 표시는 Common `@kor-travel/toast`(Radix Toast namespace)를 쓴다. 쌓는 개수와
 * 문구 모델(`lib/toasts`)은 Manager 것 그대로다. */
export default function ToastStack({
  items,
  onDismiss,
}: {
  items: ToastItem[];
  onDismiss: (id: number) => void;
}) {
  return (
    <Toast.Provider label="알림" swipeDirection="right">
      {items.map((item) => (
        <ToastCard item={item} key={item.id} onDismiss={() => onDismiss(item.id)} />
      ))}
      <Toast.Viewport label="알림 ({hotkey})" className="fixed bottom-4 right-4 z-50 flex w-[min(28rem,calc(100vw-2rem))] flex-col gap-2 items-end rounded-panel focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-kt-focus" />
    </Toast.Provider>
  );
}

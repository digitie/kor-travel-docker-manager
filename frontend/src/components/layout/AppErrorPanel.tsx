"use client";

import { Button } from "@kor-travel/ui/button";
import { createAppErrorPanel } from "@kor-travel/ui/app-error-panel";
import { useErrorRecovery } from "@kor-travel/ui/error-recovery";
import { redactText } from "@kor-travel/ui/ops";
import { ArrowLeft, RefreshCw } from "lucide-react";

import { errorRecovery } from "@/lib/error-recovery";

/** 복구 판정·자동 새로고침 1회·문구는 Common이 갖고, 화면 chrome만 Manager 것을 쓴다. */
export const AppErrorPanel = createAppErrorPanel({
  Button,
  useRecovery(error, reset) {
    const recovery = useErrorRecovery(error, reset, errorRecovery);
    // 복구 판정은 원본을 쓰고 접힌 상세 영역에도 가린 내용만 렌더링한다.
    return { ...recovery, details: redactText(recovery.details) };
  },
  render({ details, retry, goBack, title, message, standalone }) {
    return (
      <section
        role="alert"
        className={standalone ? "ops-error-shell" : "w-full min-h-[70vh] flex items-center justify-center p-6"}
      >
        <div className="ops-error-card w-full max-w-2xl flex flex-col gap-3.5 p-6">
          <p className="ops-eyebrow">화면 오류</p>
          <h1 className="font-display text-strong text-2xl font-semibold leading-tight tracking-tight">
            {title}
          </h1>
          <p className="text-secondary text-sm leading-relaxed">{message}</p>
          <div className="flex flex-wrap items-center gap-2.5 mt-1">
            <Button variant="default" type="button" onClick={retry} className="ops-button select-none ops-button--primary">
              <RefreshCw className="w-4 h-4" />
              다시 시도
            </Button>
            <Button variant="outline" type="button" onClick={goBack} className="ops-button select-none">
              <ArrowLeft className="w-4 h-4" />
              이전 화면
            </Button>
          </div>
          <details className="border-t border-line pt-3 mt-1">
            <summary className="text-secondary text-xs cursor-pointer pointer-coarse:py-3.5">오류 정보</summary>
            <pre className="bg-subtle border border-line rounded-card text-ink text-xs leading-relaxed mt-2.5 max-h-44 overflow-auto p-2.5 whitespace-pre-wrap font-mono">
              {details || "no details"}
            </pre>
          </details>
        </div>
      </section>
    );
  },
});

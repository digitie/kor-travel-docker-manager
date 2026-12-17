import { createErrorRecovery } from "@kor-travel/ui/error-recovery";

export { errorRecoveryMessage, isLikelyRecoverableNextRuntimeError } from "@kor-travel/ui/error-recovery";

/** 저장소 키는 옛 Manager 키 그대로 — 배포 직후 열린 탭의 재시도 기록과 이어진다. */
export const errorRecovery = createErrorRecovery({
  storagePrefix: "kortraveldockermanager.ui.error-reload",
});
export const { errorReloadStorageKey } = errorRecovery;

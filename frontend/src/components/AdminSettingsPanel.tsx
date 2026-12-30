'use client';

import { Button } from '@kor-travel/ui/button';
import { Input } from '@kor-travel/ui/input';
import { Field, FieldLabel } from '@kor-travel/ui/field';
import {
  ApiCheckSection,
  AuthEventSection,
  SettingsWorkspace,
  useSettingsQuery,
  type AuthEventRow,
  SettingsBoundary,
  PublicApiKeyPanel,
  SettingsSection,
  type PublicApiKeyCreateInput,
  type PublicApiKeyRow,
} from '@kor-travel/ui/settings';

import { useForm, useWatch } from 'react-hook-form';
import { z } from 'zod';
import OpsDialog from './OpsDialog';

import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { withRequestId } from '@kor-travel/ui/request-id';
import { RefreshButton } from '@kor-travel/ui/refresh-button';
import {
  ApiError,
  LoginAuditEvent,
  PublicApiKeyCreateResponse,
  PublicApiKeySummary,
  apiJson,
  deleteJson,
  postJson,
} from '@/lib/api';
import { humanizeError } from '@/lib/errors';
import { InlineError } from '@kor-travel/ui/inline-error';
import { formatKst } from '@kor-travel/ui/ops';

const MIN_PASSWORD_LENGTH = 12;
const passwordSchema = z.object({
  current: z.string().min(1), next: z.string().min(MIN_PASSWORD_LENGTH), confirm: z.string(),
}).refine((value) => value.next === value.confirm && value.next !== value.current);
type PasswordValues = z.infer<typeof passwordSchema>;


type PasswordState = {
  busy: boolean;
  message: string | null;
  error: string | null;
};

type AdminSettingsPanelProps = {
  sessionKey: string | null;
  onClose: () => void;
  /** 세션이 admin 역할인지. 아니면 키 발급·폐기, 로그인 기록, 비밀번호 변경을 막고 읽기만 보인다. */
  canEdit: boolean;
};

function toKeyRow(item: PublicApiKeySummary): PublicApiKeyRow {
  return {
    id: item.public_api_key_id,
    label: item.label,
    keyHint: item.key_hint,
    state: item.state,
    createdAt: item.created_at,
    revokedAt: item.revoked_at ?? null,
  };
}

// 요청은 패널보다 오래 살 수 있다. 탭 저장소에는 확인 필요 여부만 기록하고,
// 응답이나 키 원문을 다시 연 패널에 전달하지 않는다.
const REVIEW_KEY = 'manager.public-key-review';
type KeyGate = 'idle' | 'waiting' | 'refresh' | 'review';
type KeyChange = { sessionKey: string | null; resume?: () => void };
let pendingChange: KeyChange | undefined;
let memoryReview = false;

function initialKeyGate(): KeyGate {
  if (pendingChange) return 'waiting';
  try {
    return memoryReview || window.sessionStorage.getItem(REVIEW_KEY) === '1' ? 'review' : 'idle';
  } catch {
    return memoryReview ? 'review' : 'idle';
  }
}

function markReview(required: boolean) {
  memoryReview = required;
  try {
    if (required) window.sessionStorage.setItem(REVIEW_KEY, '1');
    else window.sessionStorage.removeItem(REVIEW_KEY);
  } catch {
    // 저장소가 차단돼도 같은 페이지에서 닫기와 재개는 보호한다.
  }
}

function useAdminSettingsPanelModel({ onClose, canEdit, sessionKey }: AdminSettingsPanelProps) {
  const keyQuery = useSettingsQuery({
    sessionKey,
    queryKey: 'public-api-keys',
    read: (signal) => apiJson<PublicApiKeySummary[]>('/api/v1/admin/public-api-keys', { signal }),
  });
  // 목록 GET이 발급·폐기보다 늦어도 새 키를 잃거나 폐기된 키를 되살리지 않는다.
  // 응답의 일회용 원문은 목록 상태에 넣지 않는다.
  const [created, setCreated] = useState<PublicApiKeyRow[]>([]);
  const [revoked, setRevoked] = useState<Map<string, PublicApiKeyRow>>(() => new Map());
  const rows = new Map(created.map((row) => [row.id, row]));
  for (const item of keyQuery.data ?? []) rows.set(item.public_api_key_id, toKeyRow(item));
  const keys = Array.from(rows.values(), (row) => revoked.get(row.id) ?? row);
  const active = useRef(false);
  useLayoutEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  // 같은 세션에서 새로고침이 실패해도 마지막으로 확인한 기록은 남긴다.
  const [audit, setAudit] = useState<{ sessionKey: string; events: LoginAuditEvent[] }>();
  const auditQuery = useSettingsQuery({
    sessionKey,
    enabled: canEdit,
    queryKey: 'login-audit-events',
    read: async (signal) => {
      const events = await apiJson<LoginAuditEvent[]>('/api/v1/admin/login-audit-events?limit=80', { signal });
      if (sessionKey && !signal.aborted && active.current) setAudit({ sessionKey, events });
    },
  });
  const loadAuditEvents = auditQuery.retry;
  const [passwordState, setPasswordState] = useState<PasswordState>({
    busy: false,
    message: null,
    error: null,
  });
  const dialogRef = useRef<HTMLDivElement>(null);

  const patchPasswordState = useCallback((patch: Partial<PasswordState>) => {
    setPasswordState((current) => ({ ...current, ...patch }));
  }, []);

  const passwordForm = useForm<PasswordValues>({ defaultValues: { current: '', next: '', confirm: '' } });
  const passwordValues = useWatch({ control: passwordForm.control });
  const passwordReady = passwordSchema.safeParse(passwordValues).success;

  // 다시 그리기 전에 온 두 번째 제출도 막는다.
  const changing = useRef(false);
  const changePassword = useCallback(
    async () => {
      if (!active.current || !canEdit || !passwordReady || changing.current) return;
      changing.current = true;
      patchPasswordState({ busy: true, message: null, error: null });
      try {
        await postJson<{ ok: true }>('/api/v1/admin/password', {
          current_password: passwordValues.current,
          new_password: passwordValues.next,
        });
        if (!active.current) return;
        patchPasswordState({
          busy: false,
          message:
            '비밀번호를 변경했습니다. 다음 로그인부터 새 비밀번호를 사용합니다. ' +
            '세션 검증은 비밀번호 해시를 보지 않으므로 이미 열려 있던 세션은 ' +
            '내 것도 남의 것도 그대로 유지됩니다 — 유출이 의심되어 바꾸는 경우라면 ' +
            '기존 세션을 따로 끊어야 합니다.',
        });
        passwordForm.reset();
        // 감사 행이 변경의 눈에 보이는 증거다.
        loadAuditEvents();
      } catch (error) {
        const humanized = humanizeError(error, '비밀번호 변경');
        patchPasswordState({ busy: false, error: withRequestId(`${humanized.title} ${humanized.hint}`, humanized.requestId) });
      } finally {
        changing.current = false;
      }
    },
    [canEdit, loadAuditEvents, passwordReady, passwordValues, passwordForm, patchPasswordState]
  );

  const [keyGate, setKeyGate] = useState(initialKeyGate);
  const reloadKeys = keyQuery.retry;
  const requireReview = useCallback(() => {
    setKeyGate('review');
    setCreated([]);
    setRevoked(new Map());
    reloadKeys();
    loadAuditEvents();
  }, [loadAuditEvents, reloadKeys]);

  useLayoutEffect(() => {
    const change = pendingChange;
    if (keyGate !== 'waiting' || !canEdit) return;
    // 세션이 바뀌면 이전 요청의 완료로 새 세션의 감사를 자동 조회하지 않는다.
    if (!change) {
      setKeyGate('refresh');
      return;
    }
    change.resume = change.sessionKey === sessionKey ? requireReview : () => setKeyGate('refresh');
    return () => { delete change.resume; };
  }, [canEdit, keyGate, requireReview, sessionKey]);

  function confirmKeys() {
    if (keyGate !== 'review' || keyQuery.state !== 'ready' || auditQuery.state !== 'ready') return;
    markReview(false);
    setKeyGate('idle');
  }

  const changeKey = useCallback(async <T,>(send: () => Promise<T>) => {
    if (!active.current || !canEdit || keyGate !== 'idle' || initialKeyGate() !== 'idle') {
      throw new Error('관리자 세션과 키 변경 결과를 확인하세요.');
    }
    const change: KeyChange = { sessionKey };
    pendingChange = change;
    markReview(true);
    let uncertain = false;
    try {
      const result = await send();
      if (!active.current) throw new Error('관리자 세션을 확인하세요.');
      return result;
    } catch (error) {
      uncertain = !(error instanceof ApiError) || error.code === 'API_KEY_STATE_UNKNOWN' ||
        (error.status >= 500 && error.code !== 'API_KEY_WRITE_FAILED');
      throw error;
    } finally {
      // 이전 세션의 응답이 새 요청의 보호 표시를 지우지 않는다.
      if (pendingChange === change) {
        pendingChange = undefined;
        if (!active.current) change.resume?.();
        else if (uncertain) requireReview();
        else markReview(false);
      }
    }
  }, [canEdit, keyGate, requireReview, sessionKey]);

  const createKey = useCallback(async ({ label }: PublicApiKeyCreateInput) => {
    const result = await changeKey(() => postJson<PublicApiKeyCreateResponse>('/api/v1/admin/public-api-keys', {
      label: label || null,
    }));
    if (!active.current) throw new Error('관리자 세션을 확인하세요.');
    const row = toKeyRow(result.item);
    setCreated((current) => [row, ...current]);
    loadAuditEvents();
    return { key: result.key };
  }, [changeKey, loadAuditEvents]);

  const revokeKey = useCallback(async (publicApiKeyId: string) => {
    const result = await changeKey(() => deleteJson<PublicApiKeySummary>(
      `/api/v1/admin/public-api-keys/${encodeURIComponent(publicApiKeyId)}`
    ));
    if (!active.current) return;
    const row = toKeyRow(result);
    setRevoked((current) => new Map(current).set(row.id, row));
    loadAuditEvents();
  }, [changeKey, loadAuditEvents]);

  return {
    onClose,
    canEdit,
    keys,
    keyQuery,
    keyGate,
    requireReview,
    confirmKeys,
    sessionKey,
    audit,
    auditQuery,
    passwordState,
    dialogRef,
    loadAuditEvents,
    passwordForm,
    passwordValues,
    passwordReady,
    changePassword,
    createKey,
    revokeKey,
  };
}

type AdminSettingsPanelModel = ReturnType<typeof useAdminSettingsPanelModel>;

export default function AdminSettingsPanel(props: AdminSettingsPanelProps) {
  return (
    <SettingsBoundary sessionKey={props.sessionKey} state="ready" deniedFallback={null}>
      <SessionSettingsPanel key={props.canEdit ? 'admin' : 'reader'} {...props} />
    </SettingsBoundary>
  );
}

function SessionSettingsPanel(props: AdminSettingsPanelProps) {
  const model = useAdminSettingsPanelModel(props);
  const { onClose, dialogRef } = model;
  const checks = model.canEdit ? (
    <ApiCheckSection
      headingLevel={3}
      sessionKey={props.sessionKey}
      checks={[{ id: 'docker', label: 'Docker 데몬' }]}
      run={(id, signal) => apiJson('/api/v1/admin/api-checks/' + id, { method: 'POST', signal })}
    />
  ) : null;
  return (
    <OpsDialog
      aria-labelledby="admin-settings-title"
      className="ops-modal max-w-5xl flex flex-col focus-visible:outline-0"
      ref={dialogRef}
      tabIndex={-1}
      onClose={onClose}
    >
      <div className="ops-modal__header">
        <div>
          <p className="text-xs text-muted-foreground font-semibold">
            설정
          </p>
          <h2 className="text-lg font-semibold text-strong mt-1" id="admin-settings-title">
            인증 및 공개 API 키
          </h2>
        </div>
        <Button variant="ghost"
          aria-label="설정 닫기"
          className="ops-icon-button text-foreground"
          onClick={onClose}
          type="button"
        >
          <X className="w-5 h-5" />
        </Button>
      </div>

      <div className="min-h-0 overflow-y-auto p-4 sm:p-6">
        <SettingsWorkspace
          sections={{
            credentials: (
              <>
                <PublicKeySettings model={model} />
                <PasswordSettings model={model} />
              </>
            ),
            audit: <LoginAuditHistory model={model} />,
            checks,
          }}
        />
      </div>
    </OpsDialog>
  );
}

function PublicKeySettings({ model }: { model: AdminSettingsPanelModel }) {
  const { canEdit, keys, keyQuery, createKey, revokeKey } = model;
  const keyFailure = humanizeError(keyQuery.error, '공개 API 키 목록 조회');
  const reviewing = canEdit && model.keyGate === 'review';
  const waiting = canEdit && model.keyGate === 'waiting';
  return (
    <>
      {waiting && <p role="status">이전 키 변경 요청의 응답을 기다리고 있습니다.</p>}
      {canEdit && model.keyGate === 'refresh' && (
        <Button type="button" onClick={model.requireReview}>키 목록과 감사 기록 다시 조회</Button>
      )}
      {reviewing && (
        <div role="alert" className="mb-3 space-y-2">
          <p>키 변경 결과를 확인할 수 없습니다. 키 목록과 감사 기록을 확인하세요.</p>
          <p>발급 시각과 이름을 대조하세요. 원문을 받지 못한 새 키는 확인 후 폐기하고 다시 발급하세요.</p>
          {keyQuery.state === 'ready' && model.auditQuery.state === 'ready' && (
            <Button type="button" onClick={model.confirmKeys}>목록과 감사 기록을 확인했습니다</Button>
          )}
        </div>
      )}
      <PublicApiKeyPanel
        key={reviewing ? 'review' : 'edit'}
        canEdit={canEdit && model.keyGate === 'idle'}
        createLabel="랜덤 키 생성"
        description="키 원문은 발급 직후 한 번만 표시됩니다. 이후에는 키 힌트로 구분하세요."
        error={keyQuery.failed ? withRequestId(keyFailure.title, keyFailure.requestId) : undefined}
        headingLevel={3}
        keys={keys}
        labelPlaceholder="운영 콘솔, 테스트 클라이언트"
        loading={keyQuery.loading}
        onCreate={createKey}
        onRetry={keyQuery.retry}
        onRevoke={revokeKey}
      />
    </>
  );
}

const ADMIN_ONLY_NOTICE = '관리자만 볼 수 있습니다.';
const PASSWORD_FORM_ID = 'admin-password-form';

function authRow(event: LoginAuditEvent): AuthEventRow | null {
  if (event.event_type !== 'login' && event.event_type !== 'logout') return null;
  if (event.outcome !== 'succeeded' && event.outcome !== 'failed') return null;
  const at = event.occurred_at;
  if (!formatKst(at)) return null;
  return {
    id: event.audit_event_id,
    at,
    type: event.event_type,
    outcome: event.outcome === 'succeeded' ? 'success' : 'failure',
    username: event.attempted_username,
    reason: event.reason,
    client: clientHint(event),
  };
}

function LoginAuditHistory({ model }: { model: AdminSettingsPanelModel }) {
  const { canEdit, sessionKey, audit, auditQuery, loadAuditEvents } = model;
  if (!canEdit) {
    return (
      <SettingsSection title="로그인 기록" headingLevel={3}>
        <p className="text-sm text-muted-foreground">{ADMIN_ONLY_NOTICE}</p>
      </SettingsSection>
    );
  }
  const events = audit?.events ?? [];
  const rows = events.map(authRow);
  // 관리 작업·거부가 섞인 경우도 원본 시간순을 유지한다. 거부를 인증 실패로 치환하지 않는다.
  const standard = rows.every((row) => row !== null);
  const error = auditQuery.failed ? humanizeError(auditQuery.error, '로그인 기록 조회') : null;
  return (
    <AuthEventSection
      title="로그인 기록"
      description="로그인, 로그아웃과 관리자 작업을 한국 시간 기준 최신순으로 표시합니다."
      headingLevel={3}
      actions={<RefreshButton className="ops-button" busy={auditQuery.loading} onClick={loadAuditEvents} />}
      sessionKey={sessionKey}
      rowsSessionKey={audit?.sessionKey ?? sessionKey}
      rows={standard ? rows : []}
      loading={auditQuery.loading}
      error={error ? <InlineError role="group" className="border-0 p-0" error={error} /> : undefined}
      onRetry={loadAuditEvents}
      emptyMessage={standard ? '저장된 기록이 없습니다.' : null}
    >
      {!standard && (
        <div className="space-y-2">
          {events.map((event) => (
            <div
              className="border border-line rounded-card px-3 py-2"
              key={event.audit_event_id}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <strong className="block text-sm text-strong wrap-anywhere">
                    {eventTitle(event)}
                  </strong>
                  <span className="block text-xs text-muted-foreground mt-1 font-mono break-all">
                    {eventDetail(event)}
                  </span>
                </div>
                <span
                  className={`text-xs font-semibold shrink-0 ${
                    event.outcome === 'succeeded' ? 'text-ok' : 'text-danger'
                  }`}
                >
                  {outcomeLabel(event.outcome)}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </AuthEventSection>
  );
}

function PasswordSettings({ model }: { model: AdminSettingsPanelModel }) {
  const {
    canEdit,
    passwordState,
    passwordForm,
    passwordValues,
    passwordReady,
    changePassword,
  } = model;
  const notice = passwordState.error
    ? { tone: 'error' as const, message: passwordState.error }
    : passwordState.message
      ? { tone: 'success' as const, message: passwordState.message }
      : null;
  // Manager는 버전 조회 없이 현재·새 비밀번호 두 필드만 받는다(ADR-51 B3).
  return (
    <SettingsSection
      description="변경한 비밀번호는 다음 로그인부터 사용합니다. 이미 로그인한 세션은 유지됩니다."
      headingLevel={3}
      save={canEdit ? {
        formId: PASSWORD_FORM_ID,
        label: '비밀번호 변경',
        onSave: () => void changePassword(),
        disabled: !passwordReady,
        disabledReason: '현재 비밀번호와 새 비밀번호를 확인까지 입력하세요.',
        pending: passwordState.busy,
        notice,
      } : undefined}
      title="관리자 비밀번호 변경"
    >
      {!canEdit ? (
        <p className="text-sm text-muted-foreground">관리자만 변경할 수 있습니다.</p>
      ) : (
        <form className="space-y-3 max-w-md" id={PASSWORD_FORM_ID} onSubmit={passwordForm.handleSubmit(changePassword)}>
          <Field className="gap-0 space-y-1.5">
            <FieldLabel className="text-xs font-semibold text-foreground" htmlFor="current-password">
              현재 비밀번호
            </FieldLabel>
            <Input
              autoComplete="current-password"
              className="ops-input min-h-9 rounded-card bg-card px-3 text-sm text-strong"
              id="current-password"
              type="password"
              {...passwordForm.register('current')}
            />
          </Field>
          <Field className="gap-0 space-y-1.5">
            <FieldLabel className="text-xs font-semibold text-foreground" htmlFor="new-password">
              새 비밀번호 ({MIN_PASSWORD_LENGTH}자 이상)
            </FieldLabel>
            <Input
              autoComplete="new-password"
              className="ops-input min-h-9 rounded-card bg-card px-3 text-sm text-strong"
              id="new-password"
              type="password"
              {...passwordForm.register('next')}
            />
          </Field>
          <Field className="gap-0 space-y-1.5">
            <FieldLabel className="text-xs font-semibold text-foreground" htmlFor="confirm-password">
              새 비밀번호 확인
            </FieldLabel>
            <Input
              autoComplete="new-password"
              className="ops-input min-h-9 rounded-card bg-card px-3 text-sm text-strong"
              id="confirm-password"
              type="password"
              {...passwordForm.register('confirm')}
            />
          </Field>
          {passwordValues.next && passwordValues.next !== passwordValues.confirm ? (
            <p className="text-xs text-danger">새 비밀번호가 서로 다릅니다.</p>
          ) : null}
        </form>
      )}
    </SettingsSection>
  );
}


function eventTitle(event: LoginAuditEvent): string {
  if (event.event_type === 'logout') return `로그아웃 · ${event.attempted_username ?? '-'}`;
  if (event.event_type === 'api_key') return `API 키 · ${event.reason ?? '-'}`;
  // 비밀번호 변경 감사 행이 "로그인"으로 표시되면 설정 오류(env_not_writable 등)가
  // 실패한 로그인 시도처럼 읽혀 보안 사고로 오인된다.
  if (event.event_type === 'admin_password') {
    return `비밀번호 변경 · ${event.attempted_username ?? '-'}`;
  }
  if (event.event_type === 'runtime_pin') return `고정 버전 · ${event.reason ?? '-'}`;
  if (event.event_type === 'backup') return `백업 · ${event.reason ?? '-'}`;
  if (event.event_type !== 'login') return '기타 관리 작업';
  return `로그인 · ${event.attempted_username ?? '-'}`;
}

function clientHint(event: LoginAuditEvent): string {
  const ip = event.client_ip_hash ? `ip:${event.client_ip_hash.slice(0, 10)}` : 'ip:-';
  const ua = event.user_agent_hash ? `ua:${event.user_agent_hash.slice(0, 10)}` : 'ua:-';
  return `${ip} · ${ua}`;
}

function eventDetail(event: LoginAuditEvent): string {
  const at = formatKst(event.occurred_at) ?? event.occurred_at;
  return `${at} · ${event.reason ?? '-'} · ${clientHint(event)}`;
}

function outcomeLabel(outcome: LoginAuditEvent['outcome']): string {
  if (outcome === 'pending') return '결과 확인 필요';
  if (outcome === 'succeeded') return '성공';
  if (outcome === 'denied') return '거부';
  if (outcome === 'failed') return '실패';
  return outcome;
}

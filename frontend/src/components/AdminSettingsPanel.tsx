'use client';

import { Button } from '@kor-travel/ui/button';
import { Input } from '@kor-travel/ui/input';
import { Field, FieldLabel } from '@kor-travel/ui/field';
import {
  ApiCheckSection,
  SettingsBoundary,
  PublicApiKeyPanel,
  SettingsSection,
  type PublicApiKeyCreateInput,
  type PublicApiKeyRow,
} from '@kor-travel/ui/settings';

import { useForm, useWatch } from 'react-hook-form';
import { z } from 'zod';
import OpsDialog from './OpsDialog';

import { useCallback, useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { RefreshButton } from '@kor-travel/ui/refresh-button';
import {
  LoginAuditEvent,
  PublicApiKeyCreateResponse,
  PublicApiKeySummary,
  apiJson,
  deleteJson,
  postJson,
} from '@/lib/api';
import { HumanError, humanizeError } from '@/lib/errors';
import { InlineError } from '@kor-travel/ui/inline-error';

const MIN_PASSWORD_LENGTH = 12;
const passwordSchema = z.object({
  current: z.string().min(1), next: z.string().min(MIN_PASSWORD_LENGTH), confirm: z.string(),
}).refine((value) => value.next === value.confirm && value.next !== value.current);
type PasswordValues = z.infer<typeof passwordSchema>;


type PublicKeyState = {
  loading: boolean;
  error: HumanError | null;
  keys: PublicApiKeySummary[] | null;
};

type AuditState = {
  events: LoginAuditEvent[] | null;
  error: HumanError | null;
};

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
    revokedAt: item.revoked_at,
  };
}

function useAdminSettingsPanelModel({ onClose, canEdit }: AdminSettingsPanelProps) {
  const [keyState, setKeyState] = useState<PublicKeyState>({ loading: true, error: null, keys: null });
  const [auditState, setAuditState] = useState<AuditState>({ events: null, error: null });
  const [passwordState, setPasswordState] = useState<PasswordState>({
    busy: false,
    message: null,
    error: null,
  });
  const dialogRef = useRef<HTMLDivElement>(null);

  const patchPasswordState = useCallback((patch: Partial<PasswordState>) => {
    setPasswordState((current) => ({ ...current, ...patch }));
  }, []);

  const loadPublicKeys = useCallback(async () => {
    // 새로고침을 시작할 때 이전 실패를 지운다 — 안 지우면 다시 불러온 뒤에도 예전 실패가 남는다.
    setKeyState((current) => ({ ...current, loading: true, error: null }));
    try {
      const keys = await apiJson<PublicApiKeySummary[]>('/api/v1/admin/public-api-keys');
      setKeyState({ loading: false, error: null, keys });
    } catch (error) {
      setKeyState((current) => ({
        ...current,
        loading: false,
        error: humanizeError(error, '공개 API 키 목록 조회'),
      }));
    }
  }, []);

  const loadAuditEvents = useCallback(async () => {
    // 로그인 기록은 admin 전용 경로다. 권한이 없으면 부르지 않는다(403을 오류로 보이지 않는다).
    if (!canEdit) return;
    setAuditState((current) => ({ ...current, error: null }));
    try {
      const events = await apiJson<LoginAuditEvent[]>('/api/v1/admin/login-audit-events?limit=80');
      setAuditState({ events, error: null });
    } catch (error) {
      setAuditState((current) => ({
        ...current,
        error: humanizeError(error, '로그인 기록 조회'),
      }));
    }
  }, [canEdit]);

  useEffect(() => {
    void loadPublicKeys();
    void loadAuditEvents();
  }, [loadAuditEvents, loadPublicKeys]);

  const passwordForm = useForm<PasswordValues>({ defaultValues: { current: '', next: '', confirm: '' } });
  const passwordValues = useWatch({ control: passwordForm.control });
  const passwordReady = passwordSchema.safeParse(passwordValues).success;

  const changePassword = useCallback(
    async () => {
      if (!canEdit || !passwordReady || passwordState.busy) return;
      patchPasswordState({ busy: true, message: null, error: null });
      try {
        await postJson<{ ok: true }>('/api/v1/admin/password', {
          current_password: passwordValues.current,
          new_password: passwordValues.next,
        });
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
        await loadAuditEvents();
      } catch (error) {
        const humanized = humanizeError(error, '비밀번호 변경');
        patchPasswordState({ busy: false, error: `${humanized.title} ${humanized.hint}` });
      }
    },
    [canEdit, loadAuditEvents, passwordReady, passwordState.busy, passwordValues, passwordForm, patchPasswordState]
  );

  // PublicApiKeyPanel이 진행·성공·실패 안내와 확인창을 그린다. 여기서는 전송과 목록 갱신만 한다.
  const createKey = useCallback(async ({ label }: PublicApiKeyCreateInput) => {
    const result = await postJson<PublicApiKeyCreateResponse>('/api/v1/admin/public-api-keys', {
      label: label || null,
    });
    setKeyState((current) => ({ ...current, keys: [result.item, ...(current.keys ?? [])] }));
    void loadAuditEvents();
    return { key: result.key };
  }, [loadAuditEvents]);

  const revokeKey = useCallback(async (publicApiKeyId: string) => {
    const result = await deleteJson<PublicApiKeySummary>(
      `/api/v1/admin/public-api-keys/${encodeURIComponent(publicApiKeyId)}`
    );
    setKeyState((current) => ({
      ...current,
      keys: (current.keys ?? []).map((item) =>
        item.public_api_key_id === result.public_api_key_id ? result : item
      ),
    }));
    void loadAuditEvents();
  }, [loadAuditEvents]);

  return {
    onClose,
    canEdit,
    keyState,
    auditState,
    passwordState,
    dialogRef,
    loadPublicKeys,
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
      <SessionSettingsPanel {...props} />
    </SettingsBoundary>
  );
}

function SessionSettingsPanel(props: AdminSettingsPanelProps) {
  const model = useAdminSettingsPanelModel(props);
  const {
    onClose,
    dialogRef,
  } = model;
  return (
    <OpsDialog
      aria-labelledby="admin-settings-title"
      className="ops-modal max-w-5xl flex flex-col focus-visible:outline-0"
      ref={dialogRef}

      tabIndex={-1}
     onClose={onClose}>
      <div className="ops-modal__header">
        <div>
          <p className="text-xs text-secondary font-semibold">
            설정
          </p>
          <h2 className="text-lg font-semibold text-strong mt-1" id="admin-settings-title">
            인증 및 공개 API 키
          </h2>
        </div>
        <Button variant="ghost"
          className="ops-icon-button"
          onClick={onClose}
          type="button"
        >
          <X className="w-5 h-5" />
        </Button>
      </div>

      <div className="overflow-y-auto p-6 grid grid-cols-1 lg:grid-cols-2 gap-5">
        <PublicKeySettings model={model} />

        <LoginAuditHistory model={model} />

        <PasswordSettings model={model} />

        {model.canEdit && (
          <ApiCheckSection
            sessionKey={props.sessionKey}
            checks={[{ id: 'docker', label: 'Docker 데몬' }]}
            run={(id, signal) => apiJson('/api/v1/admin/api-checks/' + id, { method: 'POST', signal })}
          />
        )}
      </div>
    </OpsDialog>
  );
}

function PublicKeySettings({ model }: { model: AdminSettingsPanelModel }) {
  const { canEdit, keyState, loadPublicKeys, createKey, revokeKey } = model;
  return (
    <div className="min-w-0 lg:col-span-2">
      <PublicApiKeyPanel
        canEdit={canEdit}
        createLabel="랜덤 키 생성"
        description="생성된 키는 DB에 hash와 hint로 저장되며, 평문은 생성 직후 한 번만 표시됩니다."
        error={keyState.error ? keyState.error.title : undefined}
        headingLevel={3}
        keys={keyState.keys?.map(toKeyRow) ?? null}
        labelPlaceholder="운영 콘솔, 테스트 클라이언트"
        loading={keyState.loading}
        onCreate={createKey}
        onRetry={() => void loadPublicKeys()}
        onRevoke={revokeKey}
      />
    </div>
  );
}

const ADMIN_ONLY_NOTICE = '관리자만 볼 수 있습니다.';
const PASSWORD_FORM_ID = 'admin-password-form';

function LoginAuditHistory({ model }: { model: AdminSettingsPanelModel }) {
  const { canEdit, auditState, loadAuditEvents } = model;
  return (
    <SettingsSection
      actions={canEdit ? (
        <RefreshButton className="ops-button" onClick={() => void loadAuditEvents()} />
      ) : undefined}
      description="로그인 시도, 성공, 실패, 로그아웃과 key 관리 이벤트를 최신순으로 표시합니다."
      headingLevel={3}
      title="로그인 기록"
    >
      {!canEdit ? (
        <p className="text-sm text-secondary">{ADMIN_ONLY_NOTICE}</p>
      ) : (
        <div className="space-y-2">
          {auditState.events === null ? (
            <p className="text-sm text-secondary">기록을 불러오는 중입니다.</p>
          ) : auditState.events.length === 0 ? (
            <p className="text-sm text-secondary">저장된 기록이 없습니다.</p>
          ) : (
            auditState.events.map((event) => (
              <div
                className="border border-line rounded-card px-3 py-2"
                key={event.audit_event_id}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <strong className="block text-sm text-strong">
                      {eventTitle(event)}
                    </strong>
                    <span className="block text-xs text-secondary mt-1 font-mono break-all">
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
            ))
          )}
          {auditState.error ? (
            <div className="mt-3">
              <InlineError error={auditState.error} />
            </div>
          ) : null}
        </div>
      )}
    </SettingsSection>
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
  return (
    <SettingsSection
      description="`.env`의 비밀번호 해시 한 줄만 바뀝니다. 재기동 없이 즉시 적용되고, 진행 중인 세션은 끊기지 않습니다."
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
        <p className="text-sm text-secondary">관리자만 변경할 수 있습니다.</p>
      ) : (
        <form className="space-y-3 max-w-md" id={PASSWORD_FORM_ID} onSubmit={passwordForm.handleSubmit(changePassword)}>
          <Field className="gap-0 space-y-1.5">
            <FieldLabel className="text-xs font-semibold text-secondary" htmlFor="current-password">
              현재 비밀번호
            </FieldLabel>
            <Input
              autoComplete="current-password"
              className="ops-input min-h-9 rounded-card border-line bg-card px-3 text-sm text-strong"
              id="current-password"
              type="password"
              {...passwordForm.register('current')}
            />
          </Field>
          <Field className="gap-0 space-y-1.5">
            <FieldLabel className="text-xs font-semibold text-secondary" htmlFor="new-password">
              새 비밀번호 ({MIN_PASSWORD_LENGTH}자 이상)
            </FieldLabel>
            <Input
              autoComplete="new-password"
              className="ops-input min-h-9 rounded-card border-line bg-card px-3 text-sm text-strong"
              id="new-password"
              type="password"
              {...passwordForm.register('next')}
            />
          </Field>
          <Field className="gap-0 space-y-1.5">
            <FieldLabel className="text-xs font-semibold text-secondary" htmlFor="confirm-password">
              새 비밀번호 확인
            </FieldLabel>
            <Input
              autoComplete="new-password"
              className="ops-input min-h-9 rounded-card border-line bg-card px-3 text-sm text-strong"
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
  return `로그인 · ${event.attempted_username ?? '-'}`;
}

function eventDetail(event: LoginAuditEvent): string {
  const ip = event.client_ip_hash ? `ip:${event.client_ip_hash.slice(0, 10)}` : 'ip:-';
  const ua = event.user_agent_hash ? `ua:${event.user_agent_hash.slice(0, 10)}` : 'ua:-';
  return `${event.occurred_at} · ${event.reason ?? '-'} · ${ip} · ${ua}`;
}

function outcomeLabel(outcome: LoginAuditEvent['outcome']): string {
  if (outcome === 'succeeded') return '성공';
  if (outcome === 'denied') return '거부';
  if (outcome === 'failed') return '실패';
  return outcome;
}

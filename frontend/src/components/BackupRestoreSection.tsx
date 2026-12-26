'use client';

// Common 백업 엔진(manifest v2) 목록·drill·복원 교체. 복원 대화는 Common `RestoreSwapDialog`(계획 → 사유·정확 문구 →
// 단계 진행)이고 서버가 문구·token·권한을 다시 판정한다. Manager 고유 동작: 확인은 `usePanelConfirm`(패널에 묶임),
// 파괴적 동작 표시(`destructive` 변형·`data-dangerous`), 권한은 `/auth/me` 역할을 `hasAdminRole`로만 읽는다 —
// drill은 operator, 복원 교체는 admin. 역할을 모르면(형식 오류·확인 중) 버튼을 그리지 않는다(fail-closed).
import { hasAdminRole } from '@kor-travel/ui/admin-identity';
import type { AdminRolesState } from '@kor-travel/ui/admin-roles-notice';
import { BackupHistoryTable, RestoreSwapDialog } from '@kor-travel/ui/backup-restore';
import {
  BACKUP_UNUSABLE_STATES,
  RestoreRejectedError,
  type BackupRecord,
  type RestoreExecuteRequest,
  type RestorePlan,
  type RestoreRun,
} from '@kor-travel/ui/backup-restore-model';
import { Button } from '@kor-travel/ui/button';
import type { ConfirmFn } from '@kor-travel/ui/confirm-dialog';
import { InlineError } from '@kor-travel/ui/inline-error';
import { ErrorText } from '@kor-travel/ui/request-id-note';
import { formatKst } from '@kor-travel/ui/ops';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  ApiError,
  apiJson,
  postJson,
  type EngineBackupListResponse,
  type EngineDrillJob,
  type LegacyCandidatesResponse,
} from '@/lib/api';
import { errorText, humanizeError, type HumanError } from '@/lib/errors';
import { formatBytes } from '@/lib/format';
import { restoreRejectedText, withFixedPhaseText } from '@/lib/restoreErrors';
import { startOnce } from '@/lib/startOnce';

const ENGINE_COLUMNS = ['created_at', 'role', 'backup_id', 'dump_format', 'size', 'revision', 'sha256', 'state'] as const;
const ENGINE_HEADER_LABELS = { revision: 'alembic' };
/** 4xx 거절 코드(서버가 판정을 끝내고 거절). 그 밖의 실패는 결과 불명 — 대화가 진행을 조회한다. */
const REJECT_STATUS = new Set([400, 401, 403, 404, 409, 422]);

function formatEngineTime(iso: string): string {
  return formatKst(iso) ?? '—';
}

function enginePath(role: string, rest: string): string {
  return `/api/v1/backup-engine/${encodeURIComponent(role)}${rest}`;
}

/** 실행 요청 실패를 대화 계약으로 옮긴다: 서버가 거절했으면 `RestoreRejectedError`(계획 다시 조회 안내).
 * 대화가 이 문구를 그대로 보이므로 서버 문구 대신 정해 둔 글을 넘긴다. */
async function executeRestore(role: string, request: RestoreExecuteRequest): Promise<{ run_id: string }> {
  try {
    return await postJson<{ run_id: string }>(enginePath(role, '/restore'), request);
  } catch (error) {
    if (error instanceof ApiError && REJECT_STATUS.has(error.status)) {
      throw new RestoreRejectedError(error.code ?? `HTTP_${error.status}`, restoreRejectedText(error));
    }
    throw error;
  }
}

export type BackupRestoreSectionProps = {
  /** 백업 이력 패널의 역할 필터(`all`이면 전체). */
  role: string;
  /** `/auth/me` 역할의 공용 해석 결과. 없거나 형식 오류면 동작 버튼을 그리지 않는다. */
  roles: AdminRolesState | undefined;
  /** 패널에 묶인 확인(`usePanelConfirm`). */
  confirm: ConfirmFn;
};

type RestoreTarget = { role: string; backupId: string };

function useEngineBackups(role: string) {
  return useQuery<EngineBackupListResponse>({
    queryKey: ['backup-engine', role],
    queryFn: () => apiJson<EngineBackupListResponse>(
      role === 'all' ? '/api/v1/backup-engine/backups' : `/api/v1/backup-engine/backups?role=${encodeURIComponent(role)}`),
    retry: false,
  });
}

function useLegacyCandidates(role: string, enabled: boolean) {
  return useQuery<LegacyCandidatesResponse>({
    queryKey: ['backup-engine-legacy', role],
    queryFn: () => apiJson<LegacyCandidatesResponse>(enginePath(role, '/legacy-candidates')),
    enabled: enabled && role !== 'all',
    retry: false,
  });
}

function useDrill(confirm: ConfirmFn) {
  const queryClient = useQueryClient();
  const [job, setJob] = useState<{ role: string; jobId: string; backupId: string } | null>(null);
  const [error, setError] = useState<HumanError | null>(null);
  const start = useMutation({
    mutationKey: ['backup-drill'],
    mutationFn: ({ role, backupId }: RestoreTarget) =>
      postJson<EngineDrillJob>(enginePath(role, `/backups/${encodeURIComponent(backupId)}/drill`), {}),
    onSuccess: (started, target) => {
      setError(null);
      queryClient.setQueryData(['backup-engine-drill', target.role, started.job_id], started);
      setJob({ ...target, jobId: started.job_id });
    },
    onError: (failure) => setError(humanizeError(failure, '복원 검증(drill) 시작')),
  });
  const { data: drill, error: pollError } = useQuery<EngineDrillJob>({
    queryKey: ['backup-engine-drill', job?.role, job?.jobId],
    queryFn: () => apiJson<EngineDrillJob>(enginePath(job!.role, `/drills/${encodeURIComponent(job!.jobId)}`)),
    enabled: job !== null,
    refetchInterval: (query) => !query.state.error && query.state.data?.state === 'running' ? 3000 : false,
    retry: false,
  });
  const request = async (target: RestoreTarget) => {
    const ok = await confirm({
      title: `${target.backupId}을(를) scratch DB에 복원해 검증할까요?`,
      description: '같은 instance에 임시 DB를 만들어 복원하고 검증한 뒤 항상 지웁니다. 서비스 DB는 바꾸지 않지만 '
        + 'DB 크기만큼 디스크와 시간을 씁니다.',
      confirmLabel: '복원 검증',
    });
    if (ok) startOnce(queryClient, 'backup-drill', () => start.mutate(target));
  };
  return {
    request, job, drill, pending: start.isPending ? start.variables : null,
    error: error ?? (pollError ? humanizeError(pollError, '복원 검증 결과 조회') : null),
  };
}

function DrillStatus({ drill, error }: { drill: EngineDrillJob | undefined; error: HumanError | null }) {
  if (error) return <div className="mb-3"><InlineError error={error} /></div>;
  if (!drill) return null;
  if (drill.state === 'running') {
    return <p className="text-xs text-strong mb-3" role="status" data-slot="engine-drill-status">복원 검증(drill)이 진행 중입니다. 이 화면을 닫아도 계속됩니다.</p>;
  }
  const result = drill.result;
  const ok = drill.state === 'succeeded' && result?.ok === true;
  return (
    <div className={`rounded-card border p-3 mb-3 text-xs ${ok ? 'border-line' : 'border-danger'}`} role="status" data-slot="engine-drill-status" data-ok={ok}>
      <p className={ok ? 'text-strong' : 'text-danger font-semibold'}>
        {ok ? '복원 검증을 통과했습니다(scratch DB는 지웠습니다).' : '복원 검증을 통과하지 못했습니다.'}
      </p>
      {drill.error ? <p className="text-secondary mt-1 break-all font-mono">{drill.error}</p> : null}
      {result?.findings.length ? (
        <ul className="mt-1 grid gap-0.5">
          {result.findings.map((finding) => (
            <li key={`${finding.code}:${finding.message}`}>
              <code>{finding.code}</code>{finding.message ? ` — ${finding.message}` : ''}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function RowActions({ item, canDrill, canRestore, onDrill, onRestore, drillPending }: {
  item: BackupRecord; canDrill: boolean; canRestore: boolean; drillPending: RestoreTarget | null;
  onDrill: (target: RestoreTarget) => void; onRestore: (target: RestoreTarget) => void;
}) {
  if (BACKUP_UNUSABLE_STATES.has(item.state)) return null;
  const target = { role: item.role, backupId: item.backup_id };
  return (
    <span className="inline-flex flex-wrap justify-end gap-1">
      {canDrill ? (
        <Button size="sm" variant="outline" type="button" loading={drillPending?.backupId === item.backup_id}
          disabled={drillPending !== null}
          aria-label={`${item.backup_id} 복원 검증`} onClick={() => onDrill(target)}>
          복원 검증
        </Button>
      ) : null}
      {canRestore ? (
        <Button size="sm" variant="destructive" type="button" data-dangerous="true"
          className="ops-button--danger" aria-label={`${item.backup_id}로 복원 교체`}
          onClick={() => onRestore(target)}>
          복원
        </Button>
      ) : null}
    </span>
  );
}

/** 엔진 백업 목록 + drill + 복원 교체 대화. */
export default function BackupRestoreSection(props: BackupRestoreSectionProps) {
  return <RoleRestoreSection key={props.role} {...props} />;
}

function RoleRestoreSection({ role, roles, confirm }: BackupRestoreSectionProps) {
  const queryClient = useQueryClient();
  const { data, isLoading, error } = useEngineBackups(role);
  const canDrill = hasAdminRole(roles, 'operator');
  const canRestore = hasAdminRole(roles, 'admin');
  const legacy = useLegacyCandidates(role, canDrill);
  const drill = useDrill(confirm);
  const [target, setTarget] = useState<RestoreTarget | null>(null);
  const items = data?.backups ?? [];

  const openRestore = async (next: RestoreTarget) => {
    // 복원 대화 자체가 사유·정확 문구를 받는다. 그 앞에서 한 번 더 패널 확인을 받아 무엇을 덮는지 먼저 알린다.
    const ok = await confirm({
      title: `${next.role} DB를 ${next.backupId}로 교체하는 계획을 열까요?`,
      description: '계획 조회는 쓰기가 없습니다. 실행하면 그 role의 쓰는 컨테이너를 멈추고 DB 이름을 바꿉니다. '
        + '교체 전 DB는 보존 기간 동안 남습니다.',
      confirmLabel: '복원 계획 열기',
      destructive: true,
    });
    if (ok) setTarget(next);
  };

  return (
    <section className="border-t border-line pt-4 mt-4" aria-labelledby="engine-backup-title" data-slot="engine-backups">
      <h3 id="engine-backup-title" className="text-sm font-semibold text-strong">엔진 백업 · 복원</h3>
      <p className="text-xs text-secondary mt-1 mb-3">
        Common 백업 엔진(manifest v2) artifact입니다. 복원은 staging DB에 복원·검증한 뒤 쓰기를 멈추고 이름을 바꾸며,
        교체 후 확인이나 쓰기 서비스 재시작에 실패하면 복구가 잠깁니다. 두 DB와 서비스 상태를 확인한 뒤 관리자가 해제해야 합니다. 복원 교체는 관리자(admin)만, 복원 검증은 운영자(operator) 이상이 할 수 있습니다.
      </p>
      {legacy.data && legacy.data.items.length > 0 ? (
        <p className="text-xs text-secondary mb-3" data-slot="engine-legacy-candidates">
          엔진에 등록하지 않은 옛 백업이 {legacy.data.items.length}개 있습니다. 복원하려면{' '}
          <code>sudo -n backend/.venv/bin/ktdctl db-restore adopt-legacy {role} --file &lt;파일명&gt;</code>으로 등록하세요.
        </p>
      ) : null}
      {drill.job && <p data-slot="engine-drill-target" className="mb-1 break-all text-xs">{drill.job.role} · {drill.job.backupId}</p>}
      <DrillStatus drill={drill.drill} error={drill.error} />
      <BackupHistoryTable<BackupRecord>
        caption="엔진 백업"
        columns={ENGINE_COLUMNS}
        emptyText="엔진 백업이 없습니다."
        error={error ? <ErrorText>{errorText(error)}</ErrorText> : undefined}
        formatSize={formatBytes}
        formatTime={formatEngineTime}
        headerLabels={ENGINE_HEADER_LABELS}
        isLoading={isLoading}
        items={items}
        freshnessItems={null}
        loadingText="엔진 백업을 불러오는 중입니다."
        renderActions={canDrill || canRestore ? (item) => (
          <RowActions item={item} canDrill={canDrill} canRestore={canRestore} drillPending={drill.pending}
            onDrill={(next) => void drill.request(next)} onRestore={(next) => void openRestore(next)} />
        ) : undefined}
      />
      {target ? (
        <RestoreSwapDialog
          open
          title={`${target.role} 복원 교체`}
          onOpenChange={(open) => {
            if (!open) {
              setTarget(null);
              void queryClient.invalidateQueries({ queryKey: ['backup-engine'] });
            }
          }}
          loadPlan={() => apiJson<RestorePlan>(enginePath(target.role, `/backups/${encodeURIComponent(target.backupId)}/plan`))}
          execute={(request) => executeRestore(target.role, request)}
          loadRun={async (runId) => withFixedPhaseText(await apiJson<RestoreRun>(enginePath(target.role, `/runs/${encodeURIComponent(runId)}`)))}
        />
      ) : null}
    </section>
  );
}

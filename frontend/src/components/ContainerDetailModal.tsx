'use client';

import { Tabs, TabsList, TabsTrigger } from '@kor-travel/ui/tabs';
import { Button } from '@kor-travel/ui/button';

import OpsDialog from './OpsDialog';
import { usePanelConfirm } from '@kor-travel/ui/confirm-dialog';

import { VirtualTable } from '@kor-travel/ui/virtual-table';

import React, { useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, Boxes, HardDrive, Network, HeartPulse, KeyRound, X, Hammer } from 'lucide-react';
import { apiJson, postJson, type ContainerInspect, type ContainerMetricSnapshot } from '@/lib/api';
import { statusLabel } from '@/lib/containerPresentation';
import { formatBytes } from '@/lib/format';
import { errorText, humanizeError } from '@/lib/errors';
import { InlineError } from '@kor-travel/ui/inline-error';
import { ErrorText } from '@kor-travel/ui/request-id-note';

type TabId = 'overview' | 'resources' | 'mounts' | 'networks' | 'health' | 'env';

const TABS: Array<{ id: TabId; label: string; Icon: typeof Boxes }> = [
  { id: 'overview', label: '개요', Icon: Boxes },
  { id: 'resources', label: '리소스', Icon: Activity },
  { id: 'mounts', label: '마운트', Icon: HardDrive },
  { id: 'networks', label: '네트워크', Icon: Network },
  { id: 'health', label: '상태 검사', Icon: HeartPulse },
  { id: 'env', label: '환경 변수', Icon: KeyRound },
];

// 개발 빌드에서만 노출한다. 운영 빌드에서는 Next.js가 이 분기를 번들에서 제거한다.
//
// ⚠️ 이것이 **유일한** 방어선이다. 서버는 이 호출을 production이라고 막지 않는다 —
// `assert_manager_mutation_allowed`는 환경 선언의 정합성만 검증하고 문자열을 돌려주며,
// `assert_c6c_mutation_allowed`는 대상 service가 C6c runtime(Map 4종·pinvi-api)과 겹치지
// 않으면 그냥 반환한다. 즉 db·storage·gra·cadv·prom·geo·conc target은 production에서도
// 통과한다. `npm run dev`로 띄운 프론트를 운영 백엔드에 붙이면 NODE_ENV는 development라
// 버튼이 보이고 실제로 실행된다. 서버측 차단은 후속 과제로 분리했다(T-044).
// 그래서 아래 실행 경로에 실제 영향 범위를 밝힌 확인 절차를 둔다.
const IS_DEV = process.env.NODE_ENV !== 'production';

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(5.5rem,auto)_minmax(0,1fr)] gap-3 py-1.5 border-b border-line-soft last:border-b-0">
      <dt className="text-secondary text-xs font-medium pt-0.5">{label}</dt>
      <dd className="text-ink break-all">{value ?? <span className="text-secondary">—</span>}</dd>
    </div>
  );
}

function EmptyState({ children }: { children: React.ReactNode }) {
  return <p className="text-secondary py-6">{children}</p>;
}

const HEALTH_LABELS: Record<string, string> = {
  healthy: '정상',
  unhealthy: '비정상',
  starting: '확인 중',
};

function healthLabel(status: string | null | undefined): string {
  if (!status) return 'healthcheck 없음';
  return HEALTH_LABELS[status.toLowerCase()] ?? status;
}

function detailTimestamp(value: string | null | undefined): string | undefined {
  if (!value || value.startsWith('0001-01-01')) return undefined;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'medium' });
}

function ResourceMetric({
  label,
  value,
  detail,
}: {
  label: string;
  value: React.ReactNode;
  detail?: React.ReactNode;
}) {
  return (
    <div className="ops-detail-metric">
      <dt className="ops-detail-metric__label">{label}</dt>
      <dd className="ops-detail-metric__value">{value}</dd>
      {detail ? <dd className="ops-detail-metric__detail">{detail}</dd> : null}
    </div>
  );
}

function ResourceMetrics({ metrics }: { metrics: ContainerMetricSnapshot | null | undefined }) {
  if (!metrics?.stats_available) {
    return <EmptyState>실행 중인 컨테이너의 Docker stats를 아직 수집하지 못했습니다.</EmptyState>;
  }
  return (
    <div className="ops-detail-resources">
      <dl className="ops-detail-metric-grid">
        <ResourceMetric label="CPU 사용률" value={`${metrics.cpu_pct.toFixed(1)}%`} />
        <ResourceMetric
          label="메모리"
          value={`${formatBytes(metrics.mem_usage)} / ${formatBytes(metrics.mem_limit)}`}
          detail={`${metrics.mem_pct.toFixed(1)}% 사용`}
        />
        <ResourceMetric
          label="블록 I/O 읽기"
          value={formatBytes(metrics.io_read)}
          detail={`누적 ${formatBytes(metrics.io_read_total)}`}
        />
        <ResourceMetric
          label="블록 I/O 쓰기"
          value={formatBytes(metrics.io_write)}
          detail={`누적 ${formatBytes(metrics.io_write_total)}`}
        />
        <ResourceMetric
          label="네트워크 수신"
          value={formatBytes(metrics.network_rx_bytes)}
          detail={`${(metrics.network_rx_packets ?? 0).toLocaleString('ko-KR')} packets · 오류 ${(metrics.network_rx_errors ?? 0).toLocaleString('ko-KR')}`}
        />
        <ResourceMetric
          label="네트워크 송신"
          value={formatBytes(metrics.network_tx_bytes)}
          detail={`${(metrics.network_tx_packets ?? 0).toLocaleString('ko-KR')} packets · 오류 ${(metrics.network_tx_errors ?? 0).toLocaleString('ko-KR')}`}
        />
        <ResourceMetric
          label="프로세스(PID)"
          value={metrics.pids_current == null ? '—' : metrics.pids_current.toLocaleString('ko-KR')}
          detail={metrics.pids_limit == null ? '제한 정보 없음' : `제한 ${metrics.pids_limit.toLocaleString('ko-KR')}`}
        />
        <ResourceMetric label="마지막 샘플" value={detailTimestamp(metrics.timestamp) ?? '—'} />
      </dl>
      <p className="ops-detail-note">블록 I/O·네트워크 값은 컨테이너 재생성 시 누적값이 초기화될 수 있습니다.</p>
    </div>
  );
}

function useContainerDetailModel({
  containerId,
  containerLabel,
  targetId,
  targetServices,
  onClose,
}: {
  containerId: string;
  containerLabel: string;
  targetId?: string | null;
  dagsterActions?: React.ReactNode;
  /** target의 depends_on까지 펼친 실제 재생성 대상. 영향 범위를 사용자에게 보여 준다. */
  targetServices?: string[] | null;
  onClose: () => void;
}) {
  const { confirm, confirmation } = usePanelConfirm({ fallbackFocus: () => document.querySelector<HTMLElement>('main[tabindex]') });
  const [tab, setTab] = useState<TabId>('overview');
  const [ensureState, setEnsureState] = useState<'idle' | 'running' | 'done' | 'error'>('idle');
  const [ensureMessage, setEnsureMessage] = useState<string>('');
  const closeRef = useRef<HTMLButtonElement>(null);
  const ensureRunningRef = useRef(false);

  const { data, isLoading, error } = useQuery<ContainerInspect>({
    queryKey: ['container-inspect', containerId],
    queryFn: () => apiJson<ContainerInspect>(`/api/v1/containers/${containerId}/inspect`),
    refetchInterval: 5000,
  });

  const mounts = useMemo(() => data?.mounts ?? [], [data]);
  const networks = useMemo(
    () => Object.entries(data?.network?.networks ?? {}),
    [data]
  );
  const env = useMemo(() => data?.config?.env ?? [], [data]);
  const health = data?.state?.health ?? null;

  const runEnsure = async () => {
    if (!targetId || ensureRunningRef.current) return;
    // ensure는 target 하나가 아니라 depends_on 폐포 전체를 재생성한다(`pinvi`면 현재 21개 서비스).
    // db가 포함되면 스키마·권한 복구 스크립트까지 실행된다. 버튼 라벨만 보면 이 범위가
    // 드러나지 않으므로, 실제 대상을 세어 보여 주고 확인을 받는다.
    const services = targetServices ?? [];
    const scope = services.length ? `\n\n대상 ${services.length}개: ${services.join(', ')}` : '';
    const dbWarning = services.some((s) => /postgres/i.test(s))
      ? '\n\n⚠️ PostgreSQL이 포함됩니다. 재생성과 함께 스키마·권한 복구 스크립트가 실행됩니다.'
      : '';
    if (
      !(await confirm({
        title: `${targetId} target을 재생성할까요?`,
        description: (
          <span className="whitespace-pre-wrap">
            {`docker compose up -d --build 로 재생성합니다.${scope}${dbWarning}`}
          </span>
        ),
        confirmLabel: '재생성',
        // PostgreSQL 재생성은 스키마·권한 복구 스크립트까지 돈다 — 위험 동작으로 표시한다.
        destructive: dbWarning !== '',
      }))
    ) {
      return;
    }
    if (ensureRunningRef.current) return;
    ensureRunningRef.current = true;
    setEnsureState('running');
    setEnsureMessage('');
    try {
      await postJson(`/api/v1/targets/${targetId}/ensure`, { build: true, recreate: false });
      setEnsureState('done');
      setEnsureMessage(`${targetId} target(${services.length || '?'}개 서비스)을 재생성했습니다.`);
    } catch (e) {
      setEnsureState('error');
      setEnsureMessage(errorText(e));
    } finally {
      ensureRunningRef.current = false;
    }
  };

   return {
    containerLabel,
    targetId,
    targetServices,
    onClose,
    confirmation,
    tab,
    setTab,
    ensureState,
    ensureMessage,
    closeRef,
    data,
    isLoading,
    error,
    mounts,
    networks,
    env,
    health,
    runEnsure,
  };
}

type ContainerDetailModel = ReturnType<typeof useContainerDetailModel>;

export default function ContainerDetailModal(props: Parameters<typeof useContainerDetailModel>[0]) {
 const model = useContainerDetailModel(props);
  const {
    containerLabel,
    targetId,
    targetServices,
    onClose,
    confirmation,
    tab,
    setTab,
    ensureState,
    ensureMessage,
    closeRef,
    isLoading,
    error,
    runEnsure,
  } = model;
return (
    <>
      <OpsDialog
        aria-label={`${containerLabel} 상세 정보`}
        className="ops-modal max-w-3xl relative flex flex-col"
       onClose={onClose}>
        <div className="ops-modal__header shrink-0">
          <h3 className="text-sm font-semibold flex items-center gap-2 text-strong">
            <Boxes className="w-4 h-4 text-brand" />
            <span className="break-all">{containerLabel}</span>
          </h3>
          <Button variant="ghost"
            ref={closeRef}
            type="button"
            aria-label="닫기"
            onClick={onClose}
            className="ops-icon-button"
          >
            <X className="w-5 h-5" />
          </Button>
        </div>

        {props.dagsterActions}

        {/* 탭: 좁으면 여러 줄이 된다. 공용 높이(한 줄)를 풀어 본문과 겹치지 않게 한다. */}
        <Tabs className="flex-grow min-h-0 overflow-hidden" value={tab} onValueChange={(value) => setTab(value as TabId)}>
          <TabsList aria-label="상세 정보 분류" className="grid grid-cols-2 sm:flex w-full gap-1 px-6 py-2 group-data-horizontal/tabs:h-auto border-b border-line shrink-0">
            {TABS.map(({ id, label, Icon }) => <TabsTrigger key={id} value={id}
              id={`container-detail-tab-${id}`} aria-controls="container-detail-panel">
              <Icon className="w-3.5 h-3.5" />{label}
            </TabsTrigger>)}
          </TabsList>

        <div
          role="tabpanel"
          id="container-detail-panel"
          aria-labelledby={`container-detail-tab-${tab}`}
          // 이 div가 스크롤 컨테이너인데 내부에 포커스 가능한 요소가 없다. tabIndex가 없으면
          // 키보드만 쓰는 사용자가 패널에 포커스를 못 줘서 긴 env 목록을 스크롤할 수 없다.
          tabIndex={0}
          className="flex-grow overflow-y-auto px-6 py-4 text-xs select-text scrollbar-thin focus-visible:outline-2 focus-visible:outline-brand"
        >
          {isLoading && <EmptyState>불러오는 중…</EmptyState>}
          {error && (
            <div className="py-6">
              <InlineError error={humanizeError(error, '컨테이너 상세 정보 조회')} />
            </div>
          )}

          <ContainerOverviewTab model={model} />

          <ContainerResourcesTab model={model} />

          <ContainerMountsTab model={model} />

          <ContainerNetworksTab model={model} />

          <ContainerHealthTab model={model} />

          <ContainerEnvTab model={model} />
        </div>
        </Tabs>

        {IS_DEV && targetId ? (
          <div className="border-t border-line px-6 py-3 flex flex-wrap items-center gap-3 shrink-0">
            <Button variant="ghost"
              type="button"
              onClick={runEnsure}
              loading={ensureState === 'running'}
              className="bg-card hover:bg-subtle text-ink border border-line rounded-card min-h-[36px] px-3 text-xs inline-flex items-center gap-1.5 transition-[color,background-color,border-color] disabled:text-secondary"
              title={`${targetId} target의 depends_on 폐포 전체를 docker compose up -d --build로 재생성한다`}
            >
              <Hammer className="w-3.5 h-3.5" />
              {ensureState === 'running'
                ? '실행 중…'
                : `${targetId} ensure --build${
                    targetServices?.length ? ` (${targetServices.length}개 서비스)` : ''
                  }`}
            </Button>
            <span className="text-kt-2xs text-secondary">개발 빌드 전용</span>
            {ensureMessage ? (
              <span className={`text-kt-2xs ${ensureState === 'error' ? 'text-danger' : 'text-secondary'}`}>
                <ErrorText>{ensureMessage}</ErrorText>
              </span>
            ) : null}
          </div>
        ) : null}
      {confirmation}
    </OpsDialog>
    </>
  );
}

function ContainerEnvTab({ model }: { model: ContainerDetailModel }) {
  const {
    tab,
    data,
    env,
  } = model;
  return (<> {data && tab === 'env' && (
            env.length === 0 ? (
              <EmptyState>환경변수가 없습니다.</EmptyState>
            ) : (
              <div className="space-y-2">
                <p className="text-secondary leading-relaxed">
                  비밀 성격의 key와 접속 문자열의 비밀번호 구간은 서버에서 가려서 전달합니다
                  (<code>&lt;redacted&gt;</code>). 다만 이는 이름·패턴 기반이라 완전하지 않을 수
                  있으니, 화면 공유나 스크린샷 전에 값을 확인하세요.
                </p>
                <ul className="space-y-1">
                  {env.map((pair) => {
                    const idx = pair.indexOf('=');
                    const key = idx === -1 ? pair : pair.slice(0, idx);
                    const value = idx === -1 ? '' : pair.slice(idx + 1);
                    return (
                      <li key={key} className="grid grid-cols-[minmax(5.5rem,auto)_minmax(0,1fr)] gap-3 border-b border-line-soft py-1">
                        <span className="text-secondary break-all">{key}</span>
                        <span className="text-ink break-all">{value || '—'}</span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )
          )} </>);
}

function ContainerHealthTab({ model }: { model: ContainerDetailModel }) {
  const {
    tab,
    data,
    health,
  } = model;
  return (<> {data && tab === 'health' && (
            !health || !health.Status ? (
              <EmptyState>이 컨테이너에는 healthcheck가 정의되어 있지 않습니다.</EmptyState>
            ) : (
              <div className="space-y-3">
                <dl>
                  <Row label="상태" value={healthLabel(health.Status)} />
                  <Row label="연속 실패" value={health.FailingStreak ?? 0} />
                </dl>
                {health.Log?.length ? (
                  <div className="space-y-2">
                    <p className="text-secondary text-xs font-medium">최근 검사</p>
                    {health.Log.slice(-5).reverse().map((entry) => (
                      <div key={`${entry.Start}-${entry.End}-${entry.ExitCode}-${entry.Output}`} className="border border-line rounded-card p-2">
                        <p className="text-secondary">
                          {entry.End ?? entry.Start ?? '—'} · exit {entry.ExitCode ?? '—'}
                        </p>
                        {entry.Output ? (
                          <pre className="mt-1 whitespace-pre-wrap break-all text-ink">
                            {entry.Output.trim().slice(0, 600)}
                          </pre>
                        ) : null}
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            )
          )} </>);
}

function ContainerNetworksTab({ model }: { model: ContainerDetailModel }) {
  const {
    tab,
    data,
    networks,
  } = model;
  return (<> {data && tab === 'networks' && (
            networks.length === 0 ? (
              <EmptyState>네트워크 정보가 없습니다(host 모드일 수 있습니다).</EmptyState>
            ) : (
              <div className="space-y-4">
                {networks.map(([name, n]) => (
                  <div key={name} className="border border-line rounded-card p-3">
                    <p className="text-strong font-semibold mb-2 break-all">{name}</p>
                    <dl>
                      <Row label="IP" value={n?.ip_address} />
                      <Row label="게이트웨이" value={n?.gateway} />
                      <Row label="MAC" value={n?.mac_address} />
                      <Row
                        label="다른 이름"
                        value={n?.aliases?.length ? n.aliases.join(', ') : undefined}
                      />
                    </dl>
                  </div>
                ))}
              </div>
            )
          )} </>);
}

function ContainerMountsTab({ model }: { model: ContainerDetailModel }) {
  const {
    tab,
    data,
    mounts,
  } = model;
  return (<> {data && tab === 'mounts' && (
            mounts.length === 0 ? (
              <EmptyState>마운트가 없습니다.</EmptyState>
            ) : (
              <div>
                <VirtualTable ariaLabel="마운트" data={mounts} getRowId={(m, index) => `${m.destination ?? 'mount'}-${index}`} virtualized={false}
                  columns={[
                    { id: 'type', header: '유형', cell: ({ row }) => row.original.type ?? '—' },
                    { id: 'source', header: '원본', cell: ({ row }) => row.original.name || row.original.source || '—' },
                    { id: 'destination', header: '대상', cell: ({ row }) => row.original.destination ?? '—' },
                    { id: 'mode', header: '모드', cell: ({ row }) => row.original.rw === false ? 'ro' : row.original.mode || 'rw' },
                  ]} />
              </div>
            )
          )} </>);
}

function ContainerResourcesTab({ model }: { model: ContainerDetailModel }) {
  const {
    tab,
    data,
  } = model;
  return (<> {data && tab === 'resources' && <ResourceMetrics metrics={data.metrics} />} </>);
}

function optionalBooleanLabel(value: boolean | null | undefined) {
  if (value == null) return undefined;
  return value ? '예' : '아니오';
}

function ContainerOverviewTab({ model }: { model: ContainerDetailModel }) {
  const {
    tab,
    data,
  } = model;
  return (<> {data && tab === 'overview' && (
            <dl>
              <Row label="이미지" value={data.image} />
              <Row label="이미지 ID" value={data.image_id} />
              <Row label="이미지 태그" value={data.image_tags?.length ? data.image_tags.join(', ') : undefined} />
              <Row label="컨테이너" value={data.name} />
              <Row label="Docker ID" value={data.docker_id?.slice(0, 20)} />
              <Row label="상태" value={statusLabel(data.state?.status ?? data.status ?? '') || undefined} />
              <Row label="생성" value={detailTimestamp(data.created)} />
              <Row label="시작" value={detailTimestamp(data.state?.started_at)} />
              <Row label="재시작 횟수" value={data.restart_count ?? undefined} />
              {/* Docker는 running 중에도 ExitCode 0을 보고한다. 그대로 찍으면 '정상 종료'로 읽힌다. */}
              <Row
                label="종료 코드"
                value={data.state?.running === false ? data.state?.exit_code : undefined}
              />
              <Row label="종료" value={data.state?.running === false ? detailTimestamp(data.state.finished_at) : undefined} />
              <Row label="실행 중" value={optionalBooleanLabel(data.state?.running)} />
              <Row label="일시정지" value={optionalBooleanLabel(data.state?.paused)} />
              <Row label="OOM 종료" value={optionalBooleanLabel(data.state?.oom_killed)} />
              <Row label="오류" value={data.state?.error || undefined} />
              <Row label="재시작 정책" value={data.host_config?.restart_policy?.Name} />
              <Row label="네트워크 방식" value={data.host_config?.network_mode} />
              <Row label="작업 폴더" value={data.config?.working_dir} />
              <Row
                label="실행 명령"
                value={data.config?.cmd?.length ? data.config.cmd.join(' ') : undefined}
              />
            </dl>
          )} </>);
}

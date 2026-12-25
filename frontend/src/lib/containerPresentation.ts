import {
  Activity,
  BarChart3,
  Boxes,
  Database,
  FolderGit2,
  Gauge,
  Radio,
  ServerCog,
} from 'lucide-react';
import type { ContainerMetricSnapshot } from './api';

/** `GET /api/v1/containers`의 요소. */
export interface ContainerStatus {
  id: string;
  name: string;
  display_name?: string;
  role?: string;
  connection?: string;
  public_url?: string;
  expected_ports?: string[];
  image?: string;
  status: string;
  state: string;
  /** 원격 HTTP 응답만 관측한 항목. 로컬 Docker 상태·metrics·제어 권한을 뜻하지 않는다. */
  remote?: boolean;
  inventory_complete?: boolean;
  observed_only?: boolean;
  observed_host?: string;
  health?: string | null;
  /** 앱의 준비 상태 확인(DB 연결 등) 결과. 확인 주소가 없는 컨테이너는 null이다. */
  ready?: boolean | null;
  network_mode?: string;
  ports: string[];
  metrics?: ContainerMetricSnapshot;
  /** 이 컨테이너를 소유한 **다른** compose 프로젝트. Manager 자신의 것이면 null.
   *
   * compose service 이름은 그 프로젝트 안에서만 유일하다(weather의 `prometheus`가
   * Manager의 것과 겹친다). 그래서 Manager는 남의 컨테이너 설정을 읽지도 쓰지도
   * 않는다 — 서버가 409로 거부하므로 편집기도 처음부터 잠근다. */
  external_project?: string | null;
  config?: {
    ports: string[];
    env: Record<string, string>;
    volumes: string[];
    networks: string[];
    /** 배포 계약이 값을 고정한 환경변수 이름. 서버가 저장 시점에 변경을 거부하므로
     * 편집기도 처음부터 잠근다 — 눌러 본 뒤에야 거부를 알게 하지 않는다. */
    locked_env?: string[];
  };
}

export const NOT_READY = '준비 안 됨';

/** 떠 있지만 정상으로 볼 수 없는 까닭. Docker 상태 점검이나 앱의 준비 상태 확인에 실패했을 때만 있다. */
export function containerProblem(container: ContainerStatus): string | null {
  if (container.health === 'unhealthy') return '상태 점검 실패';
  return container.ready === false ? NOT_READY : null;
}

/** "준비 안 됨"일 때 상태 아래에 늘 보이는 설명. 응답이 없거나 늦을 때도 준비 안 됨이라 원인을 하나로 말하지 않는다. */
export const NOT_READY_HELP =
  '앱은 켜져 있지만 DB 같은 연결 대상을 쓰지 못하거나 답이 늦습니다. 다시 켜도 풀리지 않을 수 있으니 먼저 로그를 확인하세요.';

/** 원격 HTTP·미생성 선언은 로컬 Docker 실행 원장에 섞지 않는다. */
export function visibleLocalContainers(containers: ContainerStatus[], includeStopped = false): ContainerStatus[] {
  return containers.filter((container) =>
    !container.remote && !['not_created', 'not created', 'offline'].includes(container.status) &&
    (includeStopped || ['running', 'restarting', 'error', 'dead'].includes(container.status))
  );
}

export interface MetricHistoryPoint {
  timestamp: string;
  cpu_pct: number;
  mem_pct: number;
  io_read: number;
  io_write: number;
}

// 상태 칸은 Docker의 원문(running/not_created…)을 그대로 보여 줬는데 같은 화면의 KPI는
// 한국어라 어휘가 이중이었다. 표시는 한국어로 통일하고 원문은 title 속성으로 남긴다.
const STATUS_LABELS: Record<string, string> = {
  running: '실행 중',
  exited: '중지됨',
  offline: '연결 끊김',
  paused: '일시정지',
  restarting: '재시작 중',
  starting: '시작 중',
  created: '생성됨',
  not_created: '미생성',
  'not created': '미생성',
  dead: '비정상 종료',
  error: '오류',
  up: '원격 응답 정상',
  auth: '원격 응답 정상(로그인 필요)',
  denied: '원격 접근 거부(상태 주소의 접근 규칙 확인)',
  down: '원격 응답 오류',
  refused: '원격 접속 거절(앱이 멈췄거나 접속이 제한됨)',
  unreachable: '원격 서버에 닿지 않음',
  remote: '원격(미관측)',
};

/** 매핑에 없으면 **원문을 그대로** 돌려준다 — 새 상태값이 생겨도 화면이 비지 않는다. */
export const statusLabel = (status: string): string =>
  STATUS_LABELS[(status || '').toLowerCase()] ?? status;

// role은 내부 식별자(map-api, metrics-exporter…)라 처음 보는 사람에게 의미가 없다.
const ROLE_LABELS: Record<string, string> = {
  postgresql: '데이터베이스',
  rustfs: '오브젝트 저장소',
  prometheus: '메트릭 수집',
  grafana: '메트릭 시각화',
  cadvisor: '컨테이너 메트릭',
  'metrics-exporter': '메트릭 노출',
};

/** 분기 순서가 곧 우선순위다.
 *
 * 넓은 패턴(`api`, `ui`)을 먼저 두면 좁은 패턴이 도달하지 못한다 — 예: `geocoder-api`는
 * `-api`에, `geocoder-ui`는 `ui`에 먼저 걸려 "지오코더"가 영원히 나오지 않는다. 좁은
 * 것부터 검사한다. 이 순서를 바꿀 때는 그 사실을 먼저 확인하라. */
export const roleLabel = (role: string | null | undefined): string => {
  const value = (role || '').toLowerCase();
  if (!value) return '-';
  if (ROLE_LABELS[value]) return ROLE_LABELS[value];
  // `map-postgresql`·`concierge-postgresql`처럼 접두사가 붙은 실제 role 값은 exact key와
  // 맞지 않는다(config/docker-targets.yml). 접미사로 판정한다.
  if (value.endsWith('postgresql') || value.endsWith('postgres')) return '데이터베이스';
  if (value.includes('geocoder')) return '지오코더';
  if (value.includes('dagster') || value.includes('scheduler')) return '워크플로';
  if (value.includes('mcp')) return 'MCP 서버';
  if (value.endsWith('-api') || value.includes('api')) return 'API 서버';
  if (value.includes('ui') || value.includes('web')) return '웹 UI';
  return role || '-';
};

export const getStatusConfig = (status: string) => {
  const s = status.toLowerCase();
  if (s === 'running' || s === 'up' || s === 'auth') {
    return {
      dotClass: 'bg-ok animate-pulse',
      textClass: 'text-ok font-semibold',
    };
  } else if (['exited', 'offline', 'down', 'refused', 'error', 'dead'].includes(s)) {
    return {
      dotClass: 'bg-danger',
      textClass: 'text-danger font-semibold',
    };
  } else if (s === 'denied') {
    return {
      dotClass: 'bg-warn',
      textClass: 'text-warn font-semibold',
    };
  } else if (s.includes('starting') || s.includes('restarting') || s.includes('paused')) {
    return {
      dotClass: 'bg-warn animate-ping',
      textClass: 'text-warn font-semibold',
    };
  } else {
    return {
      dotClass: 'bg-disabled',
      textClass: 'text-secondary font-semibold',
    };
  }
};

/** 아이콘과 표시명. `roleLabel`과 같은 이유로 좁은 패턴부터 검사한다. */
export const getContainerPresentation = (container: ContainerStatus) => {
  const role = container.role || '';
  const id = container.id || '';

  if (role === 'postgresql' || id.includes('postgresql')) {
    return { Icon: Database, displayName: container.display_name || 'PostgreSQL (PostGIS)' };
  }
  if (role === 'rustfs') {
    return { Icon: FolderGit2, displayName: container.display_name || 'RustFS Store' };
  }
  if (role.includes('geocoder')) {
    return { Icon: ServerCog, displayName: container.display_name || 'Kor Travel Geo' };
  }
  if (role.includes('mcp')) {
    return { Icon: Radio, displayName: container.display_name || 'MCP HTTP' };
  }
  if (role.includes('scheduler') || role.includes('dagster')) {
    return { Icon: Activity, displayName: container.display_name || 'Workflow' };
  }
  if (role.includes('concierge') || role.includes('map-api') || role.includes('pinvi-api')) {
    return { Icon: ServerCog, displayName: container.display_name || 'App API' };
  }
  if (role.includes('ui') || role.includes('web')) {
    return { Icon: Boxes, displayName: container.display_name || 'Web UI' };
  }
  if (role === 'prometheus') {
    return { Icon: Activity, displayName: container.display_name || 'Prometheus 메트릭 저장소' };
  }
  if (role === 'grafana') {
    return { Icon: BarChart3, displayName: container.display_name || 'Grafana 시각화 도구' };
  }
  if (role === 'metrics-exporter') {
    return { Icon: Gauge, displayName: container.display_name || 'cAdvisor Exporter' };
  }

  return { Icon: Boxes, displayName: container.display_name || container.name };
};

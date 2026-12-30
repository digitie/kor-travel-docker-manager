import { adminHomeItem, buildAdminMenu } from '@kor-travel/ui/admin-menu';
import type { AppMenuGroup, AppMenuItem } from '@kor-travel/ui/app-menu';
import {
  Activity,
  BellRing,
  Command,
  Database,
  GitCompare,
  Pin,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

/** 메뉴, 상단 바, 문서 제목, 로그인 화면이 함께 쓰는 이름. 페이지 이름은 활성 메뉴에서 파생한다. */
export const APP_AREA = 'Docker Manager';
export const HOME_HREF = '/';
export const SETTINGS_HREF = '/settings';
/** 메뉴와 로그인 화면이 함께 쓰는 공용 메뉴 색 이름. */
export const RAIL_SERVICE = 'manager';

type NavItem = {
  id: string;
  label: string;
  icon: LucideIcon;
  href?: string;
  onClick?: () => void;
  hint?: string;
  disabled?: boolean;
};

function toMenuItem(item: NavItem): AppMenuItem {
  const base = {
    id: item.id,
    label: item.label,
    icon: <item.icon aria-hidden="true" size={16} />,
    hint: item.hint,
    disabled: item.disabled,
  };
  return item.onClick ? { ...base, onSelect: item.onClick } : { ...base, href: item.href ?? HOME_HREF };
}

export type MenuActions = {
  onOpenBackupHistory: () => void;
  onOpenCommandPalette: () => void;
  onOpenRuntimePins: () => void;
  onOpenSourceStatus: () => void;
};

/** 설정 페이지에서도 서비스 앵커는 홈의 해당 구역으로 이동한다. */
export function managerMenuGroups(actions: MenuActions, settingsPage = false): AppMenuGroup[] {
  const services: NavItem[] = [
    { id: '#service-ledger', label: '서비스 원장', icon: Database, href: '#service-ledger' },
    { id: '#service-groups', label: '앱별 상태', icon: Activity, href: '#service-groups' },
    { id: '#plane-alerts', label: '수집 경보', icon: BellRing, href: '#plane-alerts' },
  ];
  const tools: NavItem[] = [
    { id: 'command-palette', label: '빠른 명령', icon: Command, onClick: actions.onOpenCommandPalette, hint: '⌘K' },
    { id: 'backup-history', label: '백업 이력', icon: Database, onClick: actions.onOpenBackupHistory },
    { id: 'runtime-pins', label: '배포 버전 고정', icon: Pin, onClick: actions.onOpenRuntimePins },
    { id: 'source-status', label: '배포 상태 확인', icon: GitCompare, onClick: actions.onOpenSourceStatus },
  ];
  return buildAdminMenu({
    home: [adminHomeItem({ id: HOME_HREF, href: HOME_HREF })],
    domains: [
      { id: 'services', label: '서비스 관리', items: services.map(item =>
        toMenuItem(settingsPage ? { ...item, href: HOME_HREF + item.id } : item)) },
      { id: 'tools', label: '운영 도구', items: tools.map(toMenuItem) },
    ],
    system: { settings: { id: SETTINGS_HREF, href: SETTINGS_HREF } },
  });
}

'use client';

import { AdminIdentity, adminIdentityRoles } from '@kor-travel/ui/admin-identity';
import { ADMIN_HOME_MENU_LABEL, ADMIN_SYSTEM_MENU_LABELS } from '@kor-travel/ui/admin-menu';
import { AdminRolesNotice, type AdminRolesState } from '@kor-travel/ui/admin-roles-notice';
import { AdminBrandLink, AdminLogoutButton, AdminShell } from '@kor-travel/ui/admin-shell';
import { AppMenu } from '@kor-travel/ui/app-menu';
import { useEffect, useState, type ReactNode } from 'react';

import { APP_AREA, HOME_HREF, managerMenuGroups, RAIL_SERVICE, SETTINGS_HREF } from './managerMenu';

/** 공통 AdminShell의 rail/drawer 전환 기준(lg, 1024px)과 같은 값이다. 기존 export 호환용 이름이다. */
export const DRAWER_MEDIA_QUERY = '(max-width: 63.999rem)';

/** 기존 Manager rail이 "1"/"0"으로 저장해 온 키를 그대로 쓴다(공통 셸이 형식을 보존한다). */
export const SIDEBAR_COLLAPSED_KEY = 'kor-travel-docker-manager:sidebar-collapsed';
const MAIN_CONTENT_ID = 'main-content';

type AppShellProps = {
  /** rail 하단 AdminIdentity의 로그인 계정(`/auth/me`의 username). */
  username?: string | null;
  /** `/auth/me` 역할의 공용 해석 결과(`useAdminRoles`). 비면 "권한 없음", 형식 오류면 "권한 확인 불가"와 다시 시도 안내다. */
  roles?: AdminRolesState;
  /** 역할 응답 형식 오류 안내의 "다시 시도"(`/auth/me` 재조회). */
  onRetryRoles?: () => void;
  rolesRetrying?: boolean;
  /** 활성 메뉴가 페이지가 아닐 때(앵커 등) 쓸 페이지 이름. 기본은 홈 메뉴 라벨이다. */
  title?: string;
  /** 상단 바 제목 옆의 작은 설명. */
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  isLoggingOut: boolean;
  onLogout: () => void;
  settingsPage?: boolean;
  onOpenBackupHistory: () => void;
  onOpenCommandPalette: () => void;
  onOpenRuntimePins: () => void;
  onOpenSourceStatus: () => void;
};

export default function AppShell({
  username,
  roles,
  onRetryRoles,
  rolesRetrying = false,
  title,
  description,
  actions,
  children,
  isLoggingOut,
  onLogout,
  settingsPage = false,
  onOpenBackupHistory,
  onOpenCommandPalette,
  onOpenRuntimePins,
  onOpenSourceStatus,
}: AppShellProps) {
  const [activeHref, setActiveHref] = useState(HOME_HREF);

  useEffect(() => {
    if (settingsPage) return;
    const updateActiveHref = () => {
      const hash = window.location.hash;
      if (hash === '#settings' || hash === '#admin-settings') {
        window.location.replace(SETTINGS_HREF);
        return;
      }
      setActiveHref(hash || HOME_HREF);
    };
    updateActiveHref();
    window.addEventListener('hashchange', updateActiveHref);
    return () => window.removeEventListener('hashchange', updateActiveHref);
  }, [settingsPage]);

  const menuGroups = managerMenuGroups({
    onOpenBackupHistory, onOpenCommandPalette, onOpenRuntimePins, onOpenSourceStatus,
  }, settingsPage);
  // 본문 건너뛰기처럼 메뉴에 없는 앵커에서는 홈을 선택한 채로 둔다.
  const activeItemId = settingsPage ? SETTINGS_HREF :
    menuGroups.some((group) => group.items.some((item) => item.id === activeHref)) ? activeHref : HOME_HREF;
  // 같은 문서 안 앵커(#…)는 페이지가 아니므로 페이지 이름은 홈 라벨을 쓴다.
  const pageTitle = title ?? (settingsPage ? ADMIN_SYSTEM_MENU_LABELS.settings : ADMIN_HOME_MENU_LABEL);
  const identityRoles = adminIdentityRoles(roles);
  const rolesStatus = roles && roles.status !== 'pending' ? roles.status : undefined;

  return (
    <AdminShell
      actions={actions}
      area={APP_AREA}
      brand={({ collapsed }) => (
        <AdminBrandLink
          ariaLabel={`${APP_AREA} 홈`}
          brand={APP_AREA}
          className="manager-brand"
          collapsed={collapsed}
          compact="DM"
          href={HOME_HREF}
          title={APP_AREA}
        />
      )}
      collapsedStorageKey={SIDEBAR_COLLAPSED_KEY}
      description={description}
      mainClassName="manager-main"
      mainId={MAIN_CONTENT_ID}
      menu={<AppMenu activeItemId={activeItemId} groups={menuGroups} label="관리" />}
      navigationKey={settingsPage ? SETTINGS_HREF : activeHref}
      railFooter={({ collapsed }) => (
        <div className="flex flex-col gap-1">
          <AdminIdentity
            collapsed={collapsed}
            name={username}
            roles={identityRoles}
            rolesStatus={rolesStatus}
            testId="admin-identity"
          />
          <AdminLogoutButton collapsed={collapsed} pending={isLoggingOut} onLogout={onLogout} />
        </div>
      )}
      railTone="brand"
      railService={RAIL_SERVICE}
      title={pageTitle}
    >
      {roles && onRetryRoles ? (
        <AdminRolesNotice
          onRetry={onRetryRoles}
          retrying={rolesRetrying}
          status={roles.status}
          testId="admin-roles-notice"
        />
      ) : null}
      {children}
    </AdminShell>
  );
}

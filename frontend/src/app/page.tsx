import { ADMIN_HOME_MENU_LABEL } from '@kor-travel/ui/admin-menu';
import type { Metadata } from 'next';
import { isDagsterControlTarget } from '@/lib/dagsterOperations';
import { APP_AREA } from '@/components/layout/managerMenu';
import DashboardClient from '../components/DashboardClient';

export const metadata: Metadata = {
  // AppShell의 formatAdminTitle(APP_AREA, 홈 라벨)과 같은 "영역 - 페이지" 형식이다.
  title: `${APP_AREA} - ${ADMIN_HOME_MENU_LABEL}`,
  description: 'Docker 인프라 컨테이너 관리와 메트릭 운영 콘솔',
};

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ service?: string | string[] }>;
}) {
  const { service } = await searchParams;
  return <DashboardClient initialService={isDagsterControlTarget(service) ? service : undefined} />;
}

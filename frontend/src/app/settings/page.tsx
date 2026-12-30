import { ADMIN_SYSTEM_MENU_LABELS } from '@kor-travel/ui/admin-menu';
import type { Metadata } from 'next';
import DashboardClient from '@/components/DashboardClient';
import { APP_AREA } from '@/components/layout/managerMenu';

export const metadata: Metadata = {
  title: `${APP_AREA} - ${ADMIN_SYSTEM_MENU_LABELS.settings}`,
  description: '관리자 인증 및 공개 API 키 설정',
};

export default function SettingsPage() {
  return <DashboardClient settingsPage />;
}

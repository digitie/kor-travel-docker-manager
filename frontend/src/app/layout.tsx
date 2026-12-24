import type { Metadata } from "next";
import "./globals.css";
import Providers from "./providers";
import { APP_AREA } from "@/components/layout/managerMenu";

export const metadata: Metadata = {
  title: APP_AREA,
  description: "Docker 인프라 컨테이너 관리와 메트릭 운영 콘솔",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ko">
      <body className="font-sans antialiased bg-page text-strong min-h-screen">
        <Providers>
          {children}
        </Providers>
      </body>
    </html>
  );
}

import "@fontsource/gowun-dodum/400.css";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.SITE_URL ?? "http://localhost:3000"),
  title: { default: "러비", template: "%s | 러비" },
  description: "채용 공고를 대신 살펴보고, 맞을 때만 알리고, 승인받은 일만 하는 취업 에이전트예요.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body className="flex min-h-dvh flex-col">
        <aside aria-label="데모 안내" className="bg-panel px-4 py-1.5 text-center text-[13px]">
          데모 데이터예요. 사용자 A, B, C는 가상 인물이고 공고는 실제 모집 공고를 옮긴 거예요.{" "}
          <Link href="/ops" className="link font-semibold">
            소식 보내 보기
          </Link>
        </aside>
        <div className="flex-1">{children}</div>
        <footer className="mt-16 border-t border-line">
          <p className="mx-auto max-w-[1120px] px-4 py-6 text-[13px] text-mute">
            러비는 지원서를 보내지 않아요. 제출은 직접 해 주세요. 공고 내용은 바뀔 수 있으니 원문을 꼭 확인해 주세요. 우체국 그림은 AI로 만들었어요.
          </p>
        </footer>
      </body>
    </html>
  );
}

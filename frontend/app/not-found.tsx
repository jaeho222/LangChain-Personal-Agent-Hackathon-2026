import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "없는 화면" };

export default function NotFound() {
  return (
    <main className="mx-auto max-w-[1120px] px-4 py-16">
      <h1 className="text-[24px] font-bold">이 화면은 없어요</h1>
      <p className="mt-2 text-mute">주소가 틀렸거나, 데모를 처음 상태로 되돌리면서 기록이 지워졌을 수 있어요.</p>
      <Link href="/" className="link mt-5 inline-block font-semibold">
        오늘 화면으로 가기
      </Link>
    </main>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { Persona } from "@/lib/api";

const TABS = [
  ["", "오늘"],
  ["/log", "기록"],
  ["/plan", "일정"],
  ["/me", "내 정보"],
] as const;

export default function Nav({ people, user }: { people: Persona[]; user: string }) {
  const path = usePathname();
  const rest = path.replace(`/${user}`, "");
  // 실행 상세는 "기록" 아래에 있는 화면이다.
  const tab = rest.startsWith("/runs") ? "/log" : rest;
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex max-w-[1120px] flex-wrap items-center gap-x-7 px-4">
        <Link href={`/${user}`} className="flex items-center gap-1.5 py-3 text-[20px] font-bold">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/assets/clover.svg" alt="" width={26} height={26} />
          러비
        </Link>
        <nav aria-label="주 메뉴" className="order-last -mx-4 flex w-[calc(100%+2rem)] border-t border-line px-2 sm:order-none sm:mx-0 sm:w-auto sm:border-0 sm:px-0">
          {TABS.map(([to, label]) => (
            <Link
              key={to}
              href={`/${user}${to}`}
              aria-current={tab === to ? "page" : undefined}
              className={`flex-1 border-b-[3px] px-3 py-3 text-center sm:flex-none ${
                tab === to ? "border-ink font-bold" : "border-transparent text-mute hover:text-ink"
              }`}
            >
              {label}
            </Link>
          ))}
        </nav>
        <div role="group" aria-label="볼 사용자" className="ml-auto flex items-center">
          {people.map((p) => (
            <Link
              key={p.id}
              href={`/${p.id}${tab}`}
              aria-current={p.id === user ? "true" : undefined}
              className={`relative border-y border-r border-line px-3 py-1.5 text-[14px] first:border-l ${
                p.id === user ? "bg-ink font-semibold text-paper" : "text-mute hover:text-ink"
              }`}
            >
              <span className="sr-only sm:not-sr-only">사용자 </span>
              {p.name.replace("사용자 ", "")}
              {p.waiting > 0 && (
                <span className="ml-1.5 inline-block min-w-[18px] bg-ask-panel px-1 text-center text-[12px] font-bold leading-[18px] text-ask-ink">
                  <span className="sr-only">답할 제안 </span>
                  {p.waiting}
                </span>
              )}
            </Link>
          ))}
        </div>
      </div>
    </header>
  );
}

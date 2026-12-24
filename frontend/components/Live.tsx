"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { Run } from "@/lib/api";
import { EVENT } from "@/lib/words";

type Item = { id: string; status: Run["status"]; decision: Run["decision"]; type: string; title: string };

/** 판단은 뒤에서 끝난다. 일하는 중이면 자주, 아니면 가끔 새로 읽고, 새로 알릴 것이 생기면 한 줄로 알린다. */
export default function Live({ user, items }: { user: string; items: Item[] }) {
  const router = useRouter();
  const [seen, setSeen] = useState(() => new Set(items.filter(settled).map((i) => i.id + i.status)));
  const busy = items.filter((i) => i.status === "queued" || i.status === "running");

  useEffect(() => {
    const timer = setInterval(() => document.visibilityState === "visible" && router.refresh(), busy.length ? 1200 : 6000);
    return () => clearInterval(timer);
  }, [router, busy.length]);

  // 넘긴 공고는 알리지 않는다. 기록에는 남는다.
  const news = items.find((i) => settled(i) && i.decision !== "silent" && !seen.has(i.id + i.status));
  return (
    <div role="status" className="mx-auto max-w-[1120px] px-4">
      {busy.length > 0 && <p className="pt-3 text-[14px] text-mute">러비가 {EVENT[busy[0].type]} 소식을 살펴보고 있어요</p>}
      {news && (
        <p className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-l-4 border-ask bg-ask-panel px-4 py-2.5">
          <span>
            <b className="font-semibold">{news.title}</b> {news.status === "failed" ? "처리가 멈췄어요" : "소식이 왔어요"}
          </span>
          <Link href={`/${user}/runs/${news.id}`} className="link font-semibold" onClick={() => setSeen(new Set(seen).add(news.id + news.status))}>
            보기
          </Link>
          <button className="ml-auto min-h-6 text-[14px] text-mute hover:text-ink" onClick={() => setSeen(new Set(seen).add(news.id + news.status))}>
            닫기
          </button>
        </p>
      )}
    </div>
  );
}

function settled(i: Item): boolean {
  return i.status === "waiting_approval" || i.status === "done" || i.status === "failed";
}

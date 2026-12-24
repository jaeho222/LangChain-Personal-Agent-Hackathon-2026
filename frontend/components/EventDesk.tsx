"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { send, type CatalogEvent } from "@/lib/api";
import { dayLabel, EVENT, TONE, verdict } from "@/lib/words";
import { useSend } from "./useSend";

export default function EventDesk({ events, demo }: { events: CatalogEvent[]; demo: boolean }) {
  const router = useRouter();
  const { busy, error, run } = useSend();
  const next = events.find((e) => !e.status);
  const working = events.some((e) => e.status === "queued" || e.status === "running");
  useEffect(() => {
    const timer = setInterval(() => document.visibilityState === "visible" && router.refresh(), working ? 1200 : 8000);
    return () => clearInterval(timer);
  }, [router, working]);
  const push = (id: string) => run(() => send("/events", { event_id: id }));

  return (
    <section>
      <div className="flex flex-wrap items-center gap-2 border-b-2 border-ink pb-3">
        <h2 className="mr-auto text-[18px] font-bold">보낼 수 있는 소식 {events.length}건</h2>
        {next && (
          <button className="btn-go" disabled={busy} onClick={() => push(next.event_id)}>
            다음 소식 보내기
          </button>
        )}
        {demo && (
          <button className="btn" disabled={busy} onClick={() => confirm("저장한 문서와 기록을 모두 지우고 처음 상태로 되돌릴까요?") && run(() => send("/demo/reset"))}>
            처음 상태로 되돌리기
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-2 text-ask-ink">
          {error}
        </p>
      )}
      <ol>
        {events.map((e) => {
          const v = e.status ? verdict({ status: e.status, decision: e.decision }) : null;
          return (
            <li key={e.event_id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 border-b border-line py-2.5 sm:grid-cols-[92px_84px_minmax(0,1fr)_130px]">
              <span className="col-span-2 text-[13px] text-mute sm:col-span-1">{dayLabel(e.occurred_at)}</span>
              <span className="hidden text-[14px] sm:block">{e.user_name}</span>
              <span className="min-w-0">
                <span className="text-[13px] text-mute">
                  <span className="sm:hidden">{e.user_name}, </span>
                  {EVENT[e.type]}
                </span>
                <span className="block">
                  {e.posting.organization} {e.posting.title}
                </span>
              </span>
              {v ? (
                <Link href={`/${e.user_id}/runs/${e.run_id}`} className={`link text-right font-semibold ${TONE[v.tone]}`}>
                  {v.word}
                </Link>
              ) : (
                <button className="btn" disabled={busy} aria-label={`${e.event_id} 보내기`} onClick={() => push(e.event_id)}>
                  보내기
                </button>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

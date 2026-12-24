"use client";

import { useState } from "react";
import { send, type Desk } from "@/lib/api";
import { entries, monthGrid, shiftMonth, type Entry } from "@/lib/calendar";
import { dateKey, dayLabel } from "@/lib/words";
import AskReschedule from "./AskReschedule";
import { useSend } from "./useSend";

export default function Planner({ user, desk }: { user: string; desk: Desk }) {
  const today = dateKey(desk.now);
  const [month, setMonth] = useState(today.slice(0, 7));
  const { busy, error, run } = useSend();
  const all = entries(desk);
  const byDate = Map.groupBy(all, (e) => e.date);
  const shown = all.filter((e) => e.date.startsWith(month));
  const late = all.filter((e) => e.step?.overdue && !e.step.fixed);
  const check = (e: Entry) => run(() => send(`/users/${user}/steps/${e.step!.id}`, { done: !e.step!.done }));
  const [y, m] = month.split("-").map(Number);

  return (
    <div className="grid gap-x-14 gap-y-10 lg:grid-cols-[minmax(0,1fr)_340px]">
      <section aria-label="달력" className="min-w-0">
        <div className="flex items-center gap-2 border-b-2 border-ink pb-2">
          <h2 className="mr-auto text-[20px] font-bold" aria-live="polite">
            {y}년 {m}월
          </h2>
          <button className="btn" onClick={() => setMonth(shiftMonth(month, -1))}>
            지난달
          </button>
          <button className="btn" onClick={() => setMonth(shiftMonth(month, 1))}>
            다음 달
          </button>
        </div>
        <div className="grid grid-cols-7 text-center text-[13px] text-mute" aria-hidden>
          {[..."일월화수목금토"].map((d) => (
            <span key={d} className="py-2">
              {d}
            </span>
          ))}
        </div>
        <ol className="grid grid-cols-7 border-l border-t border-line">
          {monthGrid(month).map((date, i) => {
            const list = date ? (byDate.get(date) ?? []) : [];
            return (
              <li key={i} className={`min-h-14 min-w-0 border-b border-r border-line p-1 sm:min-h-24 sm:p-1.5 ${date ? "" : "bg-panel"}`}>
                {date && (
                  <>
                    <span className={`text-[13px] tabular-nums ${date === today ? "bg-ink px-1.5 py-0.5 font-bold text-paper" : ""}`}>
                      {Number(date.slice(8))}
                      {date === today && <span className="sr-only"> 오늘</span>}
                    </span>
                    {list.map((e) => (
                      <span key={e.key} className="mt-1 block">
                        <span className={`hidden truncate text-[12px] leading-snug sm:block ${tone(e)}`}>{e.text}</span>
                        <span aria-hidden className={`mx-auto block h-1.5 w-full sm:hidden ${e.step && !e.step.fixed ? "bg-leaf" : "bg-ink"}`} />
                      </span>
                    ))}
                  </>
                )}
              </li>
            );
          })}
        </ol>
      </section>

      <section aria-label="할 일">
        {late.length > 0 && (
          <div className="mb-6 bg-ask-panel p-4">
            <p className="font-bold">예정일이 지난 준비 {late.length}개</p>
            <p className="mt-1 text-[14px]">제출일은 지키면서 남은 날에 다시 놓아 드릴게요. 바뀌는 날짜는 승인한 뒤에만 반영돼요.</p>
            <AskReschedule user={user} opportunityId={late[0].opportunityId} runs={desk.runs} />
          </div>
        )}
        <h2 className="border-b-2 border-ink pb-2 font-bold">{m}월에 할 일</h2>
        {shown.length === 0 && <p className="py-3 text-mute">이달에는 일정이 없어요. 준비 일정을 승인하면 여기에 들어와요.</p>}
        <ul>
          {shown.map((e) => (
            <li key={e.key} className="border-b border-line py-2.5">
              {e.step && !e.step.fixed ? (
                <label className="flex items-start gap-3">
                  <input type="checkbox" className="mt-1 size-5 accent-(--go)" checked={e.step.done} disabled={busy} onChange={() => check(e)} />
                  <Item entry={e} />
                </label>
              ) : (
                <div className="pl-8">
                  <Item entry={e} />
                </div>
              )}
            </li>
          ))}
        </ul>
        {error && (
          <p role="alert" className="mt-3 text-ask-ink">
            {error}
          </p>
        )}
      </section>
    </div>
  );
}

function tone(e: Entry): string {
  if (e.step?.done) return "text-mute line-through";
  if (e.step?.overdue) return "text-ask-ink";
  return e.step && !e.step.fixed ? "text-leaf-ink" : "font-semibold";
}

function Item({ entry: e }: { entry: Entry }) {
  return (
    <span>
      <span className={e.step?.done ? "text-mute line-through" : e.step && !e.step.fixed ? "" : "font-semibold"}>{e.text}</span>
      <span className="block text-[13px] text-mute">
        {dayLabel(e.date)}, {e.source}
        {e.step?.fixed && ", 옮길 수 없는 제출일"}
        {e.step?.overdue && !e.step.fixed && <b className="font-semibold text-ask-ink"> 예정일이 지났어요</b>}
      </span>
    </span>
  );
}

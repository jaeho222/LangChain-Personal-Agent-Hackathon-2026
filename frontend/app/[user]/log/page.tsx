import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import Clover from "@/components/Clover";
import { fromApi, type Desk, type Run } from "@/lib/api";
import { dayLabel, dollars, duration, engineLabel, EVENT, timeLabel, TONE, verdict } from "@/lib/words";

export const metadata: Metadata = { title: "기록" };

const FILTERS: [string, string, (r: Run) => boolean][] = [
  ["all", "전체", () => true],
  ["ask", "답이 필요함", (r) => r.status === "waiting_approval" || r.status === "failed" || r.decision === "hold"],
  ["act", "알림", (r) => r.decision === "act"],
  ["silent", "넘김", (r) => r.decision === "silent"],
];

export default async function Log({ params, searchParams }: PageProps<"/[user]/log">) {
  const [{ user }, { show }] = await Promise.all([params, searchParams]);
  const desk = await fromApi<Desk>(`/users/${user}/desk`);
  if (!desk) notFound();
  const current = FILTERS.find(([id]) => id === show) ?? FILTERS[0];
  const rows = desk.runs.filter(current[2]);
  return (
    <main className="mx-auto max-w-[1120px] px-4 pt-8">
      <h1 className="text-[24px] font-bold">러비가 살펴본 소식</h1>
      <nav aria-label="거르기" className="mt-4 flex flex-wrap gap-x-5 gap-y-1 border-b-2 border-ink pb-2.5">
        {FILTERS.map(([id, label, test]) => (
          <Link
            key={id}
            href={`/${user}/log${id === "all" ? "" : `?show=${id}`}`}
            aria-current={id === current[0] ? "true" : undefined}
            className={id === current[0] ? "font-bold" : "text-mute hover:text-ink"}
          >
            {label} {desk.runs.filter(test).length}
          </Link>
        ))}
      </nav>
      <ul>
        {rows.map((r) => {
          const v = verdict(r);
          return (
            <li key={r.id} className="grid grid-cols-[48px_minmax(0,1fr)] gap-x-4 border-b border-line py-4 md:grid-cols-[110px_48px_minmax(0,1fr)_120px_130px]">
              <p className="col-span-2 mb-1 text-[13px] text-mute md:col-span-1 md:mb-0">
                {dayLabel(r.occurred_at)} <span className="md:block">{timeLabel(r.occurred_at)}</span>
              </p>
              <Clover checks={r.checks} size={48} />
              <div className="min-w-0">
                <p className="text-[13px] text-mute">{EVENT[r.event_type]}</p>
                <Link href={`/${user}/runs/${r.id}`} className="link font-semibold">
                  {r.posting.organization} {r.posting.title}
                </Link>
                <p className="mt-0.5 font-voice">{r.question || r.reason || r.error}</p>
              </div>
              <p className={`col-start-2 mt-1 font-semibold md:col-start-auto md:mt-0 ${TONE[v.tone]}`}>{v.word}</p>
              <p className="col-start-2 text-[13px] text-mute md:col-start-auto md:text-right">
                {engineLabel(r.engine)} <span className="md:block">{duration(r.working_ms)}, {dollars(r.cost_usd)}</span>
              </p>
            </li>
          );
        })}
      </ul>
      {rows.length === 0 && <p className="py-8 text-mute">여기에 해당하는 소식이 없어요.</p>}
    </main>
  );
}

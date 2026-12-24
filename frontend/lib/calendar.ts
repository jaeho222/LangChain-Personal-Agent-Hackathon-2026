import type { Desk, Plan, Posting } from "./api";
import { dateKey } from "./words.ts";

export type Entry = {
  key: string;
  date: string;
  text: string;
  source: string;
  opportunityId: string;
  step: Plan["steps"][number] | null;
};

/** 승인한 준비 일정과 관심 공고의 마감을 날짜순으로 합친다. */
export function entries(desk: Pick<Desk, "plans" | "watchlist" | "applications">): Entry[] {
  const planned = new Set(desk.plans.map((p) => p.posting.opportunity_id));
  const steps = desk.plans.flatMap((p) =>
    p.steps.map((s) => ({
      key: `step-${s.id}`,
      date: s.date,
      text: s.text,
      source: p.posting.organization,
      opportunityId: p.posting.opportunity_id,
      step: s,
    })),
  );
  const seen = new Set<string>();
  const deadlines = [...desk.watchlist, ...desk.applications]
    .filter((o: Posting) => {
      const fresh = o.deadline && !planned.has(o.opportunity_id) && !seen.has(o.opportunity_id);
      seen.add(o.opportunity_id);
      return fresh;
    })
    .map((o) => ({
      key: `deadline-${o.opportunity_id}`,
      date: dateKey(o.deadline!),
      text: `${o.title} 마감`,
      source: o.organization,
      opportunityId: o.opportunity_id,
      step: null,
    }));
  return [...steps, ...deadlines].sort((a, b) => a.date.localeCompare(b.date));
}

/** 일요일부터 시작하는 한 달. 빈칸은 null. month는 "2026-11" 꼴. */
export function monthGrid(month: string): (string | null)[] {
  const [y, m] = month.split("-").map(Number);
  const blank = new Date(Date.UTC(y, m - 1, 1)).getUTCDay();
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const cells = [
    ...Array<null>(blank).fill(null),
    ...Array.from({ length: days }, (_, i) => `${month}-${String(i + 1).padStart(2, "0")}`),
  ];
  return [...cells, ...Array<null>((7 - (cells.length % 7)) % 7).fill(null)];
}

export function shiftMonth(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + by, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

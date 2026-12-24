import type { Metadata } from "next";
import Link from "next/link";
import EventDesk from "@/components/EventDesk";
import { fromApi, type CatalogEvent, type Ops } from "@/lib/api";
import { dollars, duration, engineLabel, TOOL } from "@/lib/words";

export const metadata: Metadata = { title: "소식 보내기와 운영 현황" };
export const dynamic = "force-dynamic";

const KIND: Record<string, string> = { model: "판단", tool: "도구", blocked: "막음" };

export default async function OpsPage() {
  const [ops, events] = await Promise.all([fromApi<Ops>("/ops"), fromApi<CatalogEvent[]>("/events")]);
  if (!ops || !events) throw new Error("운영 현황을 읽지 못함");
  const facts = [
    ["워커", ops.worker_alive ? "켜져 있음" : "꺼져 있음"],
    ["새 소식을 판단하는 것", ops.engine ? engineLabel(ops.engine) : "아직 모름"],
    ["오늘 모델 비용", `${dollars(ops.spent_today_usd)} / 상한 ${dollars(ops.daily_budget_usd)}`],
    ["알림, 넘김, 확인 요청", `${ops.decisions.act ?? 0}, ${ops.decisions.silent ?? 0}, ${ops.decisions.hold ?? 0}`],
    ["승인해서 저장", `${ops.approvals.done ?? 0}건`],
    ["거절", `${ops.approvals.rejected ?? 0}건`],
    ["검사에서 막힌 제안", `${ops.approvals.blocked ?? 0}건`],
  ];
  return (
    <main className="mx-auto max-w-[1120px] px-4 pt-8">
      <Link href="/" className="link text-[14px]">
        오늘 화면으로
      </Link>
      <h1 className="mt-3 text-[24px] font-bold">소식 보내기와 운영 현황</h1>
      <p className="mt-1 mb-8 max-w-[680px] text-mute">
        실제 서비스라면 공고 수집기가 보낼 신호를 여기서 대신 보내요. 앞의 소식을 승인했는지에 따라 뒤의 판단이 달라져요.
      </p>
      {!ops.worker_alive && (
        <p className="mb-8 border-l-4 border-ask bg-ask-panel px-4 py-3">
          워커가 꺼져 있어서 보낸 소식이 처리되지 않아요. <code>docker compose up</code>으로 워커를 켜 주세요. 켜면 밀린 소식부터 이어서 처리해요.
        </p>
      )}
      <div className="grid gap-x-14 gap-y-12 lg:grid-cols-[minmax(0,1fr)_340px]">
        <EventDesk events={events} demo={ops.demo_mode} />
        <aside className="space-y-10">
          <section>
            <h2 className="border-b-2 border-ink pb-3 text-[18px] font-bold">지금</h2>
            <dl>
              {facts.map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4 border-b border-line py-2 text-[14px]">
                  <dt className="text-mute">{k}</dt>
                  <dd className="text-right">{v}</dd>
                </div>
              ))}
            </dl>
          </section>
          <section>
            <h2 className="border-b-2 border-ink pb-3 text-[18px] font-bold">걸린 시간</h2>
            <table className="w-full text-left text-[14px]">
              <thead className="text-mute">
                <tr>
                  <th className="py-2 font-normal">한 일</th>
                  <th className="py-2 text-right font-normal">횟수</th>
                  <th className="py-2 text-right font-normal">중간값</th>
                  <th className="py-2 text-right font-normal">95%</th>
                </tr>
              </thead>
              <tbody>
                {ops.tools.map((t) => (
                  <tr key={t.kind + t.name} className="border-t border-line align-top">
                    <td className="py-2 pr-2">
                      {t.kind === "tool" ? "" : `${KIND[t.kind]}: `}
                      {t.kind === "model" ? engineLabel(t.name) : (TOOL[t.name] ?? t.name)}
                      {t.failed > 0 && t.kind !== "blocked" && <span className="text-ask-ink"> (실패 {t.failed})</span>}
                    </td>
                    <td className="py-2 text-right tabular-nums">{t.calls}</td>
                    <td className="py-2 text-right tabular-nums">{duration(t.p50_ms)}</td>
                    <td className="py-2 text-right tabular-nums">{duration(t.p95_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {ops.tools.length === 0 && <p className="py-3 text-mute">아직 처리한 소식이 없어요.</p>}
          </section>
        </aside>
      </div>
    </main>
  );
}

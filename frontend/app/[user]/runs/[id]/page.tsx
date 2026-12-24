import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import ApprovalPanel from "@/components/ApprovalPanel";
import Clover, { CloverNotes } from "@/components/Clover";
import { Decline, Retry } from "@/components/RunActions";
import Trace from "@/components/Trace";
import { fromApi, type Desk, type RunDetail } from "@/lib/api";
import { dayLabel, daysLeft, dollars, duration, engineLabel, EVENT, TONE, TOOL, verdict } from "@/lib/words";

type Props = PageProps<"/[user]/runs/[id]">;

async function load({ params }: Props) {
  const { user, id } = await params;
  return { user, run: await fromApi<RunDetail>(`/users/${user}/runs/${id}`) };
}

export async function generateMetadata(props: Props): Promise<Metadata> {
  const { run } = await load(props);
  return { title: run ? run.posting.title : "없는 기록" };
}

export default async function RunPage(props: Props) {
  const { user, run } = await load(props);
  const desk = await fromApi<Desk>(`/users/${user}/desk`);
  if (!run || !desk) notFound();
  const asked = run.approvals.find((a) => a.status === "pending");
  const answered = run.approvals.filter((a) => a.status !== "pending" && a.status !== "blocked");
  const v = verdict(run);
  const tokens = run.steps.reduce((n, s) => n + s.input_tokens + s.output_tokens, 0);
  const facts = [
    ["판단한 것", engineLabel(run.engine)],
    ["부른 도구", `${run.steps.filter((s) => s.kind === "tool").length}번`],
    ["막은 시도", `${run.steps.filter((s) => s.kind === "blocked").length}번`],
    ["일한 시간", duration(run.working_ms)],
    ["모델 비용", run.engine === "rules" ? "없음" : `${dollars(run.cost_usd)} (${tokens.toLocaleString()}토큰)`],
  ];

  return (
    <main className="mx-auto max-w-[1120px] px-4 pt-8">
      <div className="flex items-start gap-4 sm:gap-6">
        <Clover checks={run.checks} size={88} />
        <div className="min-w-0">
          <p className="text-[14px] text-mute">
            {EVENT[run.event_type]}, {dayLabel(run.occurred_at)}
          </p>
          <h1 className="text-[24px] font-bold leading-tight tracking-tight sm:text-[28px]">
            {run.posting.organization} {run.posting.title}
          </h1>
          <p className="mt-1">
            <b className={`font-bold ${TONE[v.tone]}`}>{v.word}</b>
            <span className="ml-3 text-mute">{daysLeft(run.posting.deadline, desk.now)}</span>
            <a href={run.posting.source_url} target="_blank" rel="noreferrer" className="link ml-3">
              공고 원문
            </a>
          </p>
        </div>
      </div>

      <div className="mt-8 grid gap-x-14 gap-y-10 lg:grid-cols-[minmax(0,1fr)_300px] lg:grid-rows-[auto_1fr]">
        <div className="min-w-0 space-y-10">
          {run.status === "failed" && (
            <section className="bg-ask-panel p-5">
              <h2 className="text-[18px] font-bold">처리가 멈췄어요</h2>
              <p className="mt-1 mb-4">{run.error}</p>
              <Retry user={user} runId={run.id} />
            </section>
          )}
          {(run.note || run.reason) && (
            <section>
              <h2 className="sr-only">러비의 말</h2>
              <p className="font-voice text-[19px] leading-relaxed">{run.status === "done" ? run.reason : run.note}</p>
              {run.user_message && run.user_message !== run.reason && <p className="mt-2 font-voice text-[17px] leading-relaxed">{run.user_message}</p>}
              {run.question && (
                <p className="mt-3 bg-ask-panel px-4 py-3 font-voice text-[17px]">
                  {run.question}{" "}
                  <Link href={`/${user}/me`} className="link font-sans text-[15px] font-semibold">
                    내 정보에서 채우기
                  </Link>
                </p>
              )}
              {run.issues.map((i) => (
                <p key={i} className="mt-3 border-l-4 border-ask pl-3 text-[14px]">
                  검사 결과: {i}
                </p>
              ))}
            </section>
          )}
          {asked && <ApprovalPanel key={asked.id} user={user} runId={run.id} approval={asked} />}
          {answered.map((a) => (
            <section key={a.id}>
              <h2 className="border-b-2 border-ink pb-2 font-bold">
                {TOOL[a.tool]}: {a.status === "rejected" ? "거절해서 저장하지 않았어요" : a.status === "done" ? "승인한 대로 저장했어요" : "승인했어요. 저장하는 중이에요"}
              </h2>
              {a.reason && <p className="mt-2 text-mute">이유: {a.reason}</p>}
              {a.content && a.status !== "rejected" && (
                <details className="mt-2">
                  <summary className="w-fit font-semibold underline underline-offset-4">
                    저장한 내용 보기{a.content !== a.proposed && " (제안을 고쳐서 승인함)"}
                  </summary>
                  <pre tabIndex={0} aria-label="저장한 내용" className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap bg-panel p-4 font-sans">
                    {a.content}
                  </pre>
                </details>
              )}
              {a.document_id && (
                <a className="link mt-2 inline-block" href={`/api/users/${user}/documents/${a.document_id}.md`} download={`${run.posting.title}.md`}>
                  문서 내려받기
                </a>
              )}
            </section>
          ))}
        </div>

        <aside className="space-y-8 lg:row-span-2" aria-label="판단 요약">
          <section>
            <h2 className="mb-3 border-b-2 border-ink pb-2 font-bold">네 잎</h2>
            <div className="lg:[&_ul]:grid-cols-1">
              <CloverNotes checks={run.checks} />
            </div>
          </section>
          <section>
            <h2 className="border-b-2 border-ink pb-2 font-bold">이번 실행</h2>
            <dl>
              {facts.map(([k, value]) => (
                <div key={k} className="flex justify-between gap-4 border-b border-line py-2 text-[14px]">
                  <dt className="text-mute">{k}</dt>
                  <dd className="text-right tabular-nums">{value}</dd>
                </div>
              ))}
            </dl>
          </section>
          {run.evidence.length > 0 && (
            <section>
              <h2 className="border-b-2 border-ink pb-2 font-bold">판단 근거</h2>
              <ul>
                {run.evidence.map((e, i) => (
                  <li key={i} className="border-b border-line py-2 text-[14px]">
                    <span className="text-mute">{TOOL[e.tool] ?? e.tool}</span>
                    <br />
                    {e.finding}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {run.decision === "act" && !run.declined && <Decline user={user} runId={run.id} />}
          {run.declined && <p className="text-[14px] text-mute">관심 없다고 답하셨어요. 같은 분야를 두 번 거절하면 더 알리지 않아요.</p>}
        </aside>

        <section className="min-w-0">
          <h2 className="border-b-2 border-ink pb-2 font-bold">러비가 한 일</h2>
          <Trace steps={run.steps} approvals={run.approvals} />
        </section>
      </div>
    </main>
  );
}

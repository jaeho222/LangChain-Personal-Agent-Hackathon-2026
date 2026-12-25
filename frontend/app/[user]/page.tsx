import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import AskReschedule from "@/components/AskReschedule";
import Clover, { CloverNotes } from "@/components/Clover";
import Lovvy from "@/components/Lovvy";
import Scene from "@/components/Scene";
import { fromApi, type Desk, type Run, type RunDetail } from "@/lib/api";
import { entries } from "@/lib/calendar";
import { dateKey, dayLabel, daysLeft, EVENT, timeLabel, TOOL } from "@/lib/words";

export const metadata: Metadata = { title: "오늘" };

export default async function Today({ params }: PageProps<"/[user]">) {
  const { user } = await params;
  const desk = await fromApi<Desk>(`/users/${user}/desk`);
  if (!desk) notFound();
  const waiting = desk.runs.filter((r) => r.status === "waiting_approval");
  const failed = desk.runs.filter((r) => r.status === "failed");
  const done = desk.runs.filter((r) => r.status === "done");
  // 같은 공고를 나중에 다시 판단했으면 앞의 질문은 끝난 것이다.
  const latest = new Map<string, Run>();
  for (const r of done) if (!latest.has(r.posting.opportunity_id)) latest.set(r.posting.opportunity_id, r);
  const holds = [...latest.values()].filter((r) => r.decision === "hold");
  const told = done.filter((r) => r.decision === "act");
  const quiet = done.filter((r) => r.decision === "silent");
  const details = await Promise.all(waiting.map((r) => fromApi<RunDetail>(`/users/${user}/runs/${r.id}`)));
  const proposals = details.filter((d) => d !== null);

  const today = dateKey(desk.now);
  const agenda = entries(desk);
  const late = desk.plans.filter((p) => p.steps.some((s) => s.overdue && !s.fixed));
  const upcoming = agenda.filter((e) => e.date >= today && !e.step?.done).slice(0, 6);
  const [first, ...rest] = proposals;
  const nothing = !proposals.length && !holds.length && !failed.length;

  const title = (
    <h1 className="text-[15px] text-mute">
      {dayLabel(desk.now)} {timeLabel(desk.now)}까지 받은 소식 {desk.runs.length}건
    </h1>
  );

  return (
    <main className="mx-auto grid max-w-[1120px] gap-x-14 gap-y-10 px-4 pt-8 lg:grid-cols-[minmax(0,1fr)_300px]">
      <div className={first ? "min-w-0 lg:col-span-2" : "hidden"}>
        {title}
        {first && <Proposal run={first} user={user} now={desk.now} scene />}
      </div>

      <div className={`min-w-0 ${first ? "[&>section:first-child]:mt-0" : ""}`}>
        {!first && title}
        {rest.map((run) => (
          <Proposal key={run.id} run={run} user={user} now={desk.now} />
        ))}

        {failed.map((r) => (
          <section key={r.id} className="mt-6 flex items-center gap-4 bg-ask-panel p-5">
            <Lovvy pose="comfort" height={64} />
            <div>
              <h2 className="text-[18px] font-bold">{r.posting.title} 처리가 멈췄어요</h2>
              <p className="mt-1">{r.error}</p>
              <Link href={`/${user}/runs/${r.id}`} className="link mt-1 inline-block font-semibold">
                기록 보고 다시 시도하기
              </Link>
            </div>
          </section>
        ))}

        {holds.map((r) => (
          <section key={r.id} className="mt-6 flex gap-5 bg-ask-panel p-5">
            <Clover checks={r.checks} size={72} />
            <div className="min-w-0">
              <h2 className="font-voice text-[20px] leading-snug">{r.question}</h2>
              <p className="mt-2 text-[14px] text-mute">
                {r.posting.organization} {r.posting.title}, {daysLeft(r.posting.deadline, desk.now)}
              </p>
              <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
                <Link href={`/${user}/me`} className="btn-go inline-flex items-center">
                  내 정보에서 채우기
                </Link>
                <Link href={`/${user}/runs/${r.id}`} className="link">
                  왜 묻는지 보기
                </Link>
              </div>
            </div>
            <div className="-mb-5 ml-auto hidden self-end sm:block">
              <Lovvy pose="review" height={112} />
            </div>
          </section>
        ))}

        {nothing && (
          <section className="mt-5 grid items-center gap-x-7 gap-y-4 sm:grid-cols-[300px_minmax(0,1fr)]">
            <Scene name="night" preload sizes="(min-width: 640px) 300px, 100vw" className="aspect-[16/9] w-full sm:aspect-[4/3]" />
            <div>
              <h2 className="font-voice text-[20px]">지금 답하실 일은 없어요</h2>
              <p className="mt-1 text-mute">새 공고가 오면 먼저 살펴보고, 네 잎이 다 맞을 때만 말을 걸게요.</p>
            </div>
          </section>
        )}

        {told.length > 0 && <Ledger title="알려드린 소식" runs={told} user={user} now={desk.now} />}
        {quiet.length > 0 && <Ledger sorted title="알리지 않고 넘긴 소식" runs={quiet} user={user} now={desk.now} />}
      </div>

      <aside className="space-y-9" aria-label="일정과 문서">
        {late.map((p) => (
          <section key={p.posting.opportunity_id} className="bg-ask-panel p-4">
            <h2 className="font-bold">밀린 준비가 있어요</h2>
            <ul className="mt-1.5 text-[14px]">
              {p.steps
                .filter((s) => s.overdue && !s.fixed)
                .map((s) => (
                  <li key={s.id}>
                    {s.text}, <span className="text-mute">{dayLabel(s.date)}</span>
                  </li>
                ))}
            </ul>
            <AskReschedule user={user} opportunityId={p.posting.opportunity_id} runs={desk.runs} />
          </section>
        ))}

        <section>
          <h2 className="border-b-2 border-ink pb-2 font-bold">다가오는 일정</h2>
          {upcoming.length ? (
            <ul>
              {upcoming.map((e) => (
                <li key={e.key} className="grid grid-cols-[88px_1fr] gap-2 border-b border-line py-2.5 text-[14px]">
                  <span className={e.step && !e.step.fixed ? "text-mute" : "font-semibold"}>{dayLabel(e.date).replace("월 ", "/").replace("일", "")}</span>
                  <span>{e.text}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-3 text-[14px] text-mute">준비 일정을 승인하면 여기에 모여요.</p>
          )}
          <Link href={`/${user}/plan`} className="link mt-3 inline-block text-[14px]">
            달력으로 보기
          </Link>
        </section>

        <section>
          <h2 className="border-b-2 border-ink pb-2 font-bold">저장한 문서</h2>
          {desk.documents.length ? (
            <ul>
              {desk.documents.map((d) => (
                <li key={d.id} className="border-b border-line py-2.5 text-[14px]">
                  <a href={`/api/users/${user}/documents/${d.id}.md`} download={`${d.title}.md`} className="link font-semibold">
                    {d.kind === "draft" ? "자기소개서 초안" : "체크리스트"} 내려받기
                  </a>
                  <p className="mt-0.5 text-mute">{d.title}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-3 text-[14px] text-mute">아직 승인해서 저장한 문서가 없어요.</p>
          )}
        </section>
      </aside>
    </main>
  );
}

function Proposal({ run, user, now, scene }: { run: RunDetail; user: string; now: string; scene?: boolean }) {
  const asked = run.approvals.find((a) => a.status === "pending");
  if (!asked) return null;
  return (
    <section className="mt-5 border-t-2 border-ink pt-5">
      <div className="flex items-start gap-4 sm:gap-6">
        <Clover checks={run.checks} size={104} />
        <div className="min-w-0 flex-1">
          <p className="text-[14px]">
            {run.posting.organization} <b className="ml-2 font-semibold text-ask-ink">{daysLeft(run.posting.deadline, now)}</b>
          </p>
          <h2 className="mt-0.5 text-[26px] font-bold leading-tight tracking-tight sm:text-[30px]">{run.posting.title}</h2>
        </div>
      </div>
      <div className="mt-5">
        <CloverNotes checks={run.checks} />
      </div>
      <div className={scene ? "relative mt-6 lg:flex lg:min-h-[460px] lg:items-center" : "mt-5"}>
        {scene && (
          <>
            <Scene
              name="desk"
              preload
              sizes="(min-width: 1120px) 1088px, 100vw"
              className="aspect-[4/3] w-full object-[72%_50%] sm:aspect-[2/1] sm:object-center lg:object-[50%_26%] lg:absolute lg:inset-0 lg:h-full"
            />
            <div aria-hidden className="scene-shade absolute inset-0 hidden lg:block" />
          </>
        )}
        <div className={scene ? "relative pt-4 lg:w-[34%] lg:py-8 lg:pl-9 lg:text-white" : ""}>
          <p className="font-voice text-[18px] leading-relaxed">{run.note || `${TOOL[asked.tool]}, 해 둘까요?`}</p>
          <p className={`mt-2 text-[14px] text-mute ${scene ? "lg:text-white" : ""}`}>승인하면 {asked.preview?.summary}.</p>
          <Link href={`/${user}/runs/${run.id}`} className={`btn-go mt-4 inline-flex items-center ${scene ? "lg:bg-white lg:text-[#18211c]" : ""}`}>
            바뀌는 내용 보고 답하기
          </Link>
        </div>
      </div>
    </section>
  );
}

function Ledger({ title, runs, user, now, sorted }: { title: string; runs: Run[]; user: string; now: string; sorted?: boolean }) {
  return (
    <section className="mt-10">
      <div className="flex items-end justify-between border-b-2 border-ink">
        <h2 className="pb-2 font-bold">
          {title} <span className="ml-1 font-normal text-mute">{runs.length}</span>
        </h2>
        {sorted && <Scene name="sort" sizes="150px" className="aspect-[4/3] w-[104px] sm:w-[128px]" />}
      </div>
      <ul>
        {runs.map((r) => (
          <li key={r.id} className="flex gap-3.5 border-b border-line py-3.5">
            <Clover checks={r.checks} size={44} />
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-baseline justify-between gap-x-4">
                <Link href={`/${user}/runs/${r.id}`} className="link font-semibold">
                  {r.posting.organization} {r.posting.title}
                </Link>
                <span className="text-[13px] text-mute">
                  {dayLabel(r.occurred_at)}, {daysLeft(r.posting.deadline, now)}
                </span>
              </p>
              <p className="mt-0.5 font-voice">
                {r.event_type !== "NEW_OPPORTUNITY" && <span className="text-mute">[{EVENT[r.event_type]}] </span>}
                {r.reason}
                {r.declined && " 관심 없다고 답하셨어요."}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

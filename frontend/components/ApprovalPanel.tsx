"use client";

import { useEffect, useState } from "react";
import { send, type Approval, type Preview } from "@/lib/api";
import { dayLabel, TOOL } from "@/lib/words";
import Scene from "./Scene";
import { useSend } from "./useSend";

const REASONS = ["지금은 저장하지 않을래요", "분야가 안 맞아요", "일정이 안 돼요", "비슷한 걸 이미 했어요"];
const MARK = { add: "넣음", remove: "빠짐", move: "옮김", replace: "바꿈", keep: "그대로" };
const DATE = /^\d{4}-\d{2}-\d{2}$/;

export default function ApprovalPanel({ user, runId, approval }: { user: string; runId: string; approval: Approval }) {
  const original = approval.proposed ?? "";
  const [text, setText] = useState(original);
  const [editing, setEditing] = useState(false);
  const [refusing, setRefusing] = useState(false);
  const [reason, setReason] = useState(REASONS[0]);
  const [preview, setPreview] = useState<Preview>(approval.preview!);
  const { busy, error, run } = useSend();
  const base = `/users/${user}/approvals/${approval.id}`;
  const edited = text !== original;

  // 고치는 동안에도 "승인하면 바뀌는 것"이 지금 글과 같도록 서버에서 다시 계산한다.
  useEffect(() => {
    if (!editing) return;
    let stale = false;
    const timer = setTimeout(async () => {
      const next = await send<Preview>(`${base}/preview`, { content: text }).catch(() => null);
      if (next && !stale) setPreview(next);
    }, 350);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [base, editing, text]);

  const accept = () => run(() => send(`${base}/decision`, edited ? { action: "edit", content: text } : { action: "approve" }));
  const refuse = () =>
    run(async () => {
      await send(`${base}/decision`, { action: "reject", reason });
      // 첫 번째를 뺀 이유는 공고 자체를 거절한 것이다. 다음 추천이 이 이유를 읽는다.
      if (reason !== REASONS[0]) await send(`/users/${user}/runs/${runId}/decline`, { reason });
    });

  return (
    <section aria-labelledby="ask" className="border-2 border-ink">
      <Scene name="ask" preload sizes="160px" className="float-right ml-4 aspect-[4/3] w-[116px] sm:w-[156px]" />
      <div className="px-5 pt-5 sm:px-7 sm:pt-8">
        <h2 id="ask" className="text-[20px] font-bold">
          승인하면 이렇게 바뀌어요
        </h2>
        <div aria-live="polite">
          {preview.error ? (
            <p className="mt-2 bg-ask-panel px-3 py-2 text-ask-ink">이대로는 저장할 수 없어요. {preview.error}</p>
          ) : (
            <>
              <p className="mt-1">{preview.summary}.</p>
              <div className="clear-both pt-3">
                <Diff rows={preview.rows} />
              </div>
              {preview.warnings.map((w) => (
                <p key={w} className="mt-2 bg-ask-panel px-3 py-2 text-[14px]">
                  {w}.
                </p>
              ))}
            </>
          )}
        </div>
      </div>

      {approval.proposed !== null && (
        <div className="mt-6 px-5 sm:px-7">
          <div className="flex items-baseline justify-between gap-4">
            <h3 className="font-bold">{TOOL[approval.tool]}: 저장될 내용</h3>
            {editing && edited ? (
              <button className="link text-[14px]" onClick={() => setText(original)}>
                처음 제안으로 되돌리기
              </button>
            ) : (
              !editing && (
                <button className="link text-[14px] font-semibold" onClick={() => setEditing(true)}>
                  내용 고치기
                </button>
              )
            )}
          </div>
          {editing ? (
            <textarea
              aria-label="저장될 내용"
              className="field mt-2 min-h-72 py-3 leading-relaxed"
              value={text}
              maxLength={8000}
              onChange={(e) => setText(e.target.value)}
            />
          ) : (
            <pre tabIndex={0} aria-label="저장될 내용" className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap bg-panel p-4 font-sans leading-relaxed">
              {text}
            </pre>
          )}
        </div>
      )}

      <div className="mt-6 border-t border-line px-5 py-5 sm:px-7">
        {refusing ? (
          <fieldset>
            <legend className="font-bold">왜 거절하는지 알려주세요. 다음 판단에 반영할게요</legend>
            <div className="mt-2 grid gap-x-6 sm:grid-cols-2">
              {REASONS.map((r) => (
                <label key={r} className="flex min-h-10 items-center gap-2.5">
                  <input type="radio" name="reason" className="size-4 accent-(--go)" checked={reason === r} onChange={() => setReason(r)} />
                  {r}
                </label>
              ))}
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <button className="btn" disabled={busy} onClick={refuse}>
                저장하지 않고 거절하기
              </button>
              <button className="btn border-transparent" disabled={busy} onClick={() => setRefusing(false)}>
                돌아가기
              </button>
            </div>
          </fieldset>
        ) : (
          <div className="flex flex-wrap gap-2">
            <button className="btn-go" disabled={busy || !!preview.error} onClick={accept}>
              {edited ? "고친 내용으로 승인하기" : "승인하고 저장하기"}
            </button>
            <button className="btn" disabled={busy} onClick={() => setRefusing(true)}>
              거절하기
            </button>
          </div>
        )}
        {error && (
          <p role="alert" className="mt-3 text-ask-ink">
            {error}
          </p>
        )}
        <p className="mt-3 text-[14px] text-mute">답하기 전에는 아무것도 저장되지 않아요. 지원서를 대신 제출하지도 않아요.</p>
      </div>
    </section>
  );
}

function Diff({ rows }: { rows: Preview["rows"] }) {
  const show = (v: string | null) => (v === null ? "없음" : DATE.test(v) ? dayLabel(v) : v);
  return (
    <table className="w-full border-t border-ink text-left text-[14px]">
      <thead className="text-mute">
        <tr>
          <th className="w-14 py-1.5 font-normal sm:w-20">변화</th>
          <th className="py-1.5 font-normal">대상</th>
          <th className="w-[24%] py-1.5 font-normal">지금</th>
          <th className="w-[24%] py-1.5 font-normal">승인 뒤</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => {
          const same = r.kind === "keep";
          const long = (v: string | null) => (v && v.length > 60 ? `${v.length.toLocaleString()}자` : show(v));
          return (
            <tr key={i} className={`border-t border-line align-top ${same ? "text-mute" : ""}`}>
              <td className={`py-2 font-semibold ${same ? "font-normal" : r.kind === "remove" ? "text-ask-ink" : "text-leaf-ink"}`}>{MARK[r.kind]}</td>
              <td className="py-2 pr-3">{r.label}</td>
              <td className="py-2 pr-2">{same || r.kind === "add" ? long(r.before) : <del>{long(r.before)}</del>}</td>
              <td className={`py-2 ${same ? "" : "font-semibold"}`}>{long(r.after)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

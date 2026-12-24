import type { Approval, Step } from "@/lib/api";
import { dollars, duration, EVENT, stepLine, TOOL } from "@/lib/words";

const WHO = { lovvy: "러비", code: "코드", me: "나" };
const DECISION = { act: "알리기로 함", silent: "알리지 않기로 함", hold: "물어보기로 함" };

type Line = { who: keyof typeof WHO; title: string; body: string; alert?: boolean };

function read(step: Step, approvals: Approval[]): Line {
  // 단계마다 남기는 값이 달라 필요한 것만 꺼낸다.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const d = step.detail as any;
  const approval = approvals.find((a) => a.id === d.approval_id);
  switch (step.kind) {
    case "received":
      return { who: "code", title: d.retry ? "다시 시도" : "소식 도착", body: `${EVENT[step.name]} (${d.event_id})` };
    case "profile":
      return { who: "me", title: "내 정보 반영", body: "바꾼 내용을 먼저 저장하고 판단을 시작함" };
    case "checks": {
      const yes = d.checks.filter((c: { status: string }) => c.status === "yes").length;
      return { who: "code", title: "네 가지 조건 대조", body: `네 잎 중 ${yes}잎이 맞음` };
    }
    case "model": {
      const calls: string[] = d.calls ?? [];
      const used = step.input_tokens ? `, 입력 ${step.input_tokens.toLocaleString()} 출력 ${step.output_tokens.toLocaleString()}토큰, ${dollars(step.cost_usd)}` : "";
      if (!step.ok) return { who: "lovvy", title: "생각하다가 멈춤", body: d.error ?? "응답이 중간에 잘림", alert: true };
      return {
        who: "lovvy",
        title: calls.length ? "다음에 할 일 정하기" : "결론 쓰기",
        body: (calls.length ? `도구 ${calls.length}개를 부르기로 함` : "모은 근거로 판단을 적음") + used,
      };
    }
    case "tool":
      return { who: "lovvy", title: TOOL[step.name] ?? step.name, body: stepLine(step), alert: !step.ok };
    case "blocked":
      return { who: "code", title: `막음: ${TOOL[step.name] ?? step.name}`, body: d.reason, alert: true };
    case "asked":
      return { who: "lovvy", title: "승인 요청", body: `${TOOL[step.name]}, 답을 받을 때까지 멈춤` };
    case "answered": {
      const word = { approve: "승인함", edit: "고쳐서 승인함", reject: "거절함" }[d.action as string] ?? "답함";
      return { who: "me", title: word, body: [TOOL[step.name], d.reason || (approval?.status === "done" ? "이 답으로 한 번만 실행됨" : "")].filter(Boolean).join(". ") };
    }
    case "decision":
      return { who: d.issues?.length ? "code" : "lovvy", title: DECISION[step.name as keyof typeof DECISION], body: [d.reason, ...(d.issues ?? [])].join(" ") };
    default:
      return { who: "code", title: "멈춤", body: `${d.message}${d.retry ? " 잠시 후 저절로 다시 시도함" : ""}`, alert: true };
  }
}

/** 걸린 시간 막대는 이 실행에서 가장 오래 걸린 단계를 기준으로 그린다. */
export default function Trace({ steps, approvals }: { steps: Step[]; approvals: Approval[] }) {
  const longest = Math.max(1, ...steps.map((s) => s.latency_ms ?? 0));
  const base = Date.parse(steps[0]?.created_at ?? "");
  return (
    <ol>
      {steps.map((s, i) => {
        const line = read(s, approvals);
        const at = Date.parse(s.created_at);
        const before = steps[i - 1] ?? s;
        const pause = at - Date.parse(before.created_at);
        const resumed = s.attempt > before.attempt && before.attempt > 0;
        const detail = s.kind === "tool" || s.kind === "blocked" || s.kind === "checks" || s.kind === "profile";
        return (
          <li key={s.id}>
            {pause > 10_000 && <p className="border-b border-line bg-panel px-3 py-1.5 text-[13px] text-mute">{gap(pause)} 동안 멈춰 있었어요</p>}
            {resumed && <p className="border-b border-line bg-panel px-3 py-1.5 text-[13px] text-mute">저장해 둔 지점부터 이어서 실행했어요</p>}
            <div className="grid grid-cols-[42px_minmax(0,1fr)] gap-x-3 border-b border-line py-2.5 sm:grid-cols-[64px_42px_minmax(0,1fr)_120px]">
              <span className="hidden text-[13px] leading-6 text-mute tabular-nums sm:block">+{offset(at - base)}</span>
              <span className={`text-[13px] leading-6 ${line.who === "me" ? "font-bold" : "text-mute"}`}>{WHO[line.who]}</span>
              <div className="min-w-0">
                <p className={`font-semibold ${line.alert ? "text-ask-ink" : ""}`}>{line.title}</p>
                {line.body && <p className="text-[14px] text-mute">{line.body}</p>}
                {detail && (
                  <details className="mt-0.5 text-[13px]">
                    <summary className="w-fit text-mute underline underline-offset-4">주고받은 값</summary>
                    <pre tabIndex={0} aria-label={`${line.title} 값`} className="mt-1.5 max-h-72 overflow-auto whitespace-pre-wrap bg-panel p-3 text-[12px]">
                      {JSON.stringify(s.detail, null, 2)}
                    </pre>
                  </details>
                )}
              </div>
              {s.latency_ms !== null && (
                <div className="col-start-2 mt-1 flex items-center gap-2 sm:col-start-auto sm:mt-0 sm:h-6 sm:justify-end">
                  <span aria-hidden className="h-2 bg-leaf" style={{ width: Math.max(2, (s.latency_ms / longest) * 60) }} />
                  <span className="w-12 text-[13px] text-mute tabular-nums sm:text-right">{duration(s.latency_ms)}</span>
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function gap(ms: number): string {
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s}초` : s < 3600 ? `${Math.round(s / 60)}분` : s < 86_400 ? `${Math.round(s / 3600)}시간` : `${Math.round(s / 86_400)}일`;
}

function offset(ms: number): string {
  return ms < 60_000 ? `${(ms / 1000).toFixed(2)}초` : gap(ms);
}

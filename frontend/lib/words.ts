import type { Check, Run, Step } from "./api";

const KST = "Asia/Seoul";
const day = new Intl.DateTimeFormat("ko-KR", { timeZone: KST, month: "long", day: "numeric", weekday: "short" });
const clock = new Intl.DateTimeFormat("ko-KR", { timeZone: KST, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const iso = new Intl.DateTimeFormat("sv-SE", { timeZone: KST });

export const EVENT: Record<string, string> = {
  NEW_OPPORTUNITY: "새 공고",
  DUPLICATE_EVENT: "같은 공고가 다시 옴",
  USER_PROFILE_UPDATED: "내 정보가 바뀜",
  SKILL_GAP_DETECTED: "부족한 역량 발견",
  DEADLINE_APPROACHING: "마감이 다가옴",
  APPLICATION_RESULT: "지원 결과 등록",
  PLAN_OVERDUE: "준비 일정이 밀림",
};

export const TOOL: Record<string, string> = {
  get_user_profile: "내 정보 읽기",
  get_opportunity: "공고 읽기",
  check_eligibility: "자격과 마감 대조",
  check_schedule: "일정 대조",
  analyze_skill_gap: "역량 대조",
  get_application_history: "지난 판단과 거절 이력 읽기",
  get_plan_progress: "준비 일정 읽기",
  save_application_draft: "자기소개서 초안 저장",
  create_application_plan: "준비 일정 저장",
  update_career_plan: "취업 준비 계획 저장",
  add_application: "지원 목록에 추가",
  reschedule_plan: "준비 일정 옮기기",
};

export function dateKey(value: string): string {
  return value.length === 10 ? value : iso.format(new Date(value));
}

export function dayLabel(value: string): string {
  return day.format(new Date(value.length === 10 ? `${value}T12:00:00+09:00` : value));
}

export function timeLabel(value: string): string {
  return clock.format(new Date(value));
}

export function daysLeft(deadline: string | null, now: string): string {
  if (!deadline) return "상시 모집";
  const gap = Math.round((Date.parse(dateKey(deadline)) - Date.parse(dateKey(now))) / 86_400_000);
  return gap < 0 ? "마감됨" : gap === 0 ? "오늘 마감" : `${gap}일 남음`;
}

export function duration(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}초`;
}

export function dollars(usd: number): string {
  return usd === 0 ? "$0" : `$${usd.toFixed(usd < 0.1 ? 4 : 2)}`;
}

export function engineLabel(engine: string | null): string {
  return engine === null ? "대기 중" : engine === "rules" ? "규칙 판단기" : engine;
}

export type Verdict = { word: string; tone: "yes" | "ask" | "quiet" };

export function verdict(run: Pick<Run, "status" | "decision">): Verdict {
  if (run.status === "waiting_approval") return { word: "답을 기다려요", tone: "ask" };
  if (run.status === "failed") return { word: "멈췄어요", tone: "ask" };
  if (run.status !== "done") return { word: "살펴보는 중", tone: "quiet" };
  if (run.decision === "act") return { word: "알렸어요", tone: "yes" };
  if (run.decision === "hold") return { word: "확인이 필요해요", tone: "ask" };
  return { word: "넘겼어요", tone: "quiet" };
}

export const TONE = { yes: "text-leaf-ink", ask: "text-ask-ink", quiet: "text-mute" };

export function cloverLabel(checks: Check[]): string {
  if (checks.length === 0) return "아직 대조하지 않았어요";
  const word = { yes: "맞음", no: "안 맞음", unknown: "확인 필요" };
  return checks.map((c) => `${c.label} ${word[c.status]}`).join(", ");
}

/** 도구 결과를 한 줄로. 원본은 펼쳐서 볼 수 있다. */
export function stepLine(step: Step): string {
  // 도구마다 모양이 다른 JSON이라 필요한 값만 꺼내 읽는다.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const d = step.detail as any;
  const r = d.result ?? {};
  if (d.reason && !step.ok) return d.reason;
  switch (step.name) {
    case "get_user_profile":
      return `희망 분야 ${r.goals?.join(", ")}`;
    case "get_opportunity":
      return `${r.organization} ${r.title}`;
    case "check_eligibility":
      if (r.status === "eligible") return `자격 충족${r.days_to_deadline === null ? "" : `, 마감까지 ${r.days_to_deadline}일`}`;
      return r.status === "ineligible" ? `맞지 않음: ${r.failed?.join(", ")}` : `확인 필요: ${r.needs_confirmation?.join(", ")}`;
    case "check_schedule":
      return { clear: "겹치는 일정 없음", conflict: "참여 기간과 겹침", unknown: "겹치는지 확실하지 않음" }[r.status as string] ?? "";
    case "analyze_skill_gap": {
      const missing = [...(r.required_missing ?? []), ...(r.preferred_missing ?? [])];
      return missing.length ? `등록되지 않은 역량: ${missing.join(", ")}` : "공고가 말한 역량을 모두 갖춤";
    }
    case "get_application_history":
      return `이 공고 판단 ${r.decisions?.length ?? 0}건, 다른 공고 거절 ${r.declined_elsewhere?.length ?? 0}건`;
    case "get_plan_progress":
      return `전체 ${r.total}개 중 ${r.completed}개 끝냄, ${r.overdue?.length ?? 0}개 밀림`;
    default:
      return r.status === "saved" ? "승인한 내용 그대로 저장함" : "";
  }
}

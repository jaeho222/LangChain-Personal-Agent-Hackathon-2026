import type { components } from "./schema";

type S = components["schemas"];
export type Desk = S["Desk"];
export type Run = S["RunSummary"];
export type RunDetail = S["RunDetail"];
export type Step = S["StepOut"];
export type Approval = S["ApprovalOut"];
export type Preview = S["Preview"];
export type Check = S["Check"];
export type Plan = S["PlanOut"];
export type Posting = S["Posting"];
export type Persona = S["Persona"];
export type Profile = S["ProfileOut"];
export type ProfileSaved = S["ProfileSaved"];
export type CatalogEvent = S["CatalogEvent"];
export type Ops = S["Ops"];

/** 서버 컴포넌트 전용. 브라우저는 app/api 프록시를 거친다. */
export async function fromApi<T>(path: string): Promise<T | null> {
  const base = process.env.API_URL ?? "http://localhost:8000";
  const res = await fetch(`${base}/api${path}`, { cache: "no-store" });
  if (res.status === 404 || res.status === 422) return null;
  if (!res.ok) throw new Error(`API ${path} ${res.status}`);
  return res.json() as Promise<T>;
}

/** 브라우저에서 보내는 요청. 오류 문구는 서버가 쓴 것을 그대로 보여준다. */
export async function send<T>(path: string, body: unknown = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  }).catch(() => null);
  if (!res) throw new Error("서버에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 눌러 주세요.");
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "입력한 내용의 형식이 맞지 않아요.");
  }
  return data as T;
}

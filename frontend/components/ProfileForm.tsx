"use client";

import Link from "next/link";
import { useState } from "react";
import { send, type Profile, type ProfileSaved } from "@/lib/api";
import { useSend } from "./useSend";

type ListField = "goals" | "skills" | "certificates";
const LISTS: [ListField, string, number, string][] = [
  ["goals", "희망 분야", 5, "이 분야의 공고만 권해요"],
  ["skills", "보유 기술", 10, "희망 분야 공고가 많이 요구하는 순서로 골라 뒀어요"],
  ["certificates", "자격증과 어학", 10, "이미 가진 자격증의 취득 과정은 권하지 않아요"],
];

export default function ProfileForm({ profile }: { profile: Profile }) {
  const [form, setForm] = useState({
    goals: profile.goals,
    skills: profile.skills,
    certificates: profile.certificates,
    unavailable: profile.unavailable ?? [],
    year: String(profile.facts.year ?? ""),
    graduation_date: String(profile.facts.graduation_date ?? ""),
  });
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState<ProfileSaved | null>(null);
  const { busy, error, run } = useSend();
  const change = (next: Partial<typeof form>) => {
    setForm({ ...form, ...next });
    setDirty(true);
    setSaved(null);
  };

  const save = () =>
    run(async () => {
      const { year, graduation_date, ...rest } = form;
      const facts = { year: year ? Number(year) : null, graduation_date: graduation_date || null };
      setSaved(await send<ProfileSaved>(`/users/${profile.user_id}/profile`, { ...rest, facts }));
      setDirty(false);
    });

  return (
    <form
      className="space-y-10"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <section>
        <h2 className="border-b-2 border-ink pb-2 font-bold">기본 정보</h2>
        <div className="mt-4 grid gap-4 sm:grid-cols-3">
          <div>
            <span className="text-[14px] text-mute">학교</span>
            <p className="flex min-h-11 items-center">{String(profile.facts.school ?? "입력하지 않음")}</p>
          </div>
          <label>
            <span className="text-[14px] text-mute">학년</span>
            <select className="field" value={form.year} onChange={(e) => change({ year: e.target.value })}>
              <option value="">선택해 주세요</option>
              {[1, 2, 3, 4, 5, 6].map((n) => (
                <option key={n} value={n}>
                  {n}학년
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="text-[14px] text-mute">졸업 예정일</span>
            <input type="date" className="field" value={form.graduation_date} onChange={(e) => change({ graduation_date: e.target.value })} />
          </label>
        </div>
      </section>

      {LISTS.map(([field, title, max, help]) => (
        <TagList
          key={field}
          title={title}
          help={help}
          max={max}
          items={form[field]}
          suggestions={profile.suggestions[field] ?? []}
          onChange={(items) => change({ [field]: items })}
        />
      ))}

      <section>
        <h2 className="border-b-2 border-ink pb-2 font-bold">참여할 수 없는 기간</h2>
        <p className="mt-2 text-[14px] text-mute">활동 기간이 통째로 겹치는 공고는 권하지 않아요.</p>
        <ul className="mt-2 space-y-2">
          {form.unavailable.map((b, i) => {
            const edit = (part: Partial<typeof b>) => change({ unavailable: form.unavailable.map((x, j) => (j === i ? ({ ...x, ...part } as typeof b) : x)) });
            return (
              <li key={i} className="grid items-end gap-2 sm:grid-cols-[1fr_160px_160px_auto]">
                <input className="field" aria-label="이유" placeholder="예: 교환학생" value={b.reason} onChange={(e) => edit({ reason: e.target.value })} />
                <input type="date" className="field" aria-label="시작일" value={b.start} onChange={(e) => edit({ start: e.target.value })} />
                <input type="date" className="field" aria-label="종료일" value={b.end} onChange={(e) => edit({ end: e.target.value })} />
                <button type="button" className="btn" onClick={() => change({ unavailable: form.unavailable.filter((_, j) => j !== i) })}>
                  지우기
                </button>
              </li>
            );
          })}
        </ul>
        <button type="button" className="btn mt-3" onClick={() => change({ unavailable: [...form.unavailable, { reason: "", start: "", end: "" }] })}>
          기간 추가하기
        </button>
      </section>

      <section>
        <h2 className="border-b-2 border-ink pb-2 font-bold">경험</h2>
        <ul className="mt-3 list-disc pl-5">
          {profile.projects.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
        {profile.career_plan && (
          <>
            <h3 className="mt-6 font-bold">승인한 취업 준비 계획</h3>
            <pre tabIndex={0} aria-label="취업 준비 계획" className="mt-2 overflow-auto whitespace-pre-wrap bg-panel p-4 font-sans">
              {profile.career_plan}
            </pre>
          </>
        )}
      </section>

      <div className="sticky bottom-0 border-t border-line bg-paper py-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <button className="btn-go" disabled={busy || !dirty}>
            저장하기
          </button>
          <p role="status" className="text-[14px]">
            {saved &&
              (saved.rechecking ? (
                <>
                  저장했어요. 확인을 기다리던 공고를 러비가 다시 살펴보고 있어요.{" "}
                  <Link className="link font-semibold" href={`/${profile.user_id}/runs/${saved.rechecking.id}`}>
                    지켜보기
                  </Link>
                </>
              ) : (
                "저장했어요. 다음 소식부터 바뀐 정보로 판단해요."
              ))}
            {!saved && dirty && "아직 저장하지 않은 내용이 있어요."}
          </p>
        </div>
        {error && (
          <p role="alert" className="mt-2 text-ask-ink">
            {error}
          </p>
        )}
      </div>
    </form>
  );
}

function TagList(props: { title: string; help: string; max: number; items: string[]; suggestions: string[]; onChange: (items: string[]) => void }) {
  const { title, help, max, items, suggestions, onChange } = props;
  const [draft, setDraft] = useState("");
  const full = items.length >= max;
  const add = (value: string) => {
    const v = value.trim().slice(0, 30);
    if (v && !items.includes(v) && !full) onChange([...items, v]);
    setDraft("");
  };
  const left = suggestions.filter((s) => !items.includes(s)).slice(0, 6);
  return (
    <section>
      <h2 className="border-b-2 border-ink pb-2 font-bold">
        {title}{" "}
        <span className="ml-1 font-normal text-mute">
          {items.length}/{max}
        </span>
      </h2>
      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1">
        {items.map((x) => (
          <li key={x} className="flex items-center">
            <span className="font-semibold">{x}</span>
            <button type="button" aria-label={`${x} 지우기`} className="grid size-8 place-items-center text-mute hover:text-ink" onClick={() => onChange(items.filter((y) => y !== x))}>
              <svg width="12" height="12" viewBox="0 0 12 12" stroke="currentColor" strokeWidth="1.8" aria-hidden>
                <path d="m2 2 8 8M10 2l-8 8" />
              </svg>
            </button>
          </li>
        ))}
        {items.length === 0 && <li className="text-mute">아직 없어요</li>}
      </ul>
      {!full && (
        <>
          <div className="mt-2 flex max-w-md gap-2">
            <input
              className="field"
              aria-label={`${title} 추가`}
              placeholder="직접 적기"
              maxLength={30}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                // 한글을 조합하는 중의 엔터는 글자를 끝내는 엔터다.
                if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  add(draft);
                }
              }}
            />
            <button type="button" className="btn shrink-0" onClick={() => add(draft)}>
              추가
            </button>
          </div>
          {left.length > 0 && (
            <p className="mt-3 text-[14px] text-mute">
              {help}. 눌러서 추가:{" "}
              {left.map((s) => (
                <button type="button" key={s} aria-label={`${s} 추가`} className="link mr-3 min-h-7 text-ink" onClick={() => add(s)}>
                  {s}
                </button>
              ))}
            </p>
          )}
        </>
      )}
    </section>
  );
}

"use client";

import { useState } from "react";
import { send } from "@/lib/api";
import { useSend } from "./useSend";

const REASONS = ["분야가 안 맞아요", "일정이 안 돼요", "비슷한 걸 이미 했어요"];

export function Retry({ user, runId }: { user: string; runId: string }) {
  const { busy, error, run } = useSend();
  return (
    <div>
      <button className="btn-go" disabled={busy} onClick={() => run(() => send(`/users/${user}/runs/${runId}/retry`))}>
        멈춘 곳부터 다시 시도하기
      </button>
      {error && (
        <p role="alert" className="mt-2 text-ask-ink">
          {error}
        </p>
      )}
    </div>
  );
}

export function Decline({ user, runId }: { user: string; runId: string }) {
  const [open, setOpen] = useState(false);
  const { busy, error, run } = useSend();
  if (!open) {
    return (
      <button className="btn" onClick={() => setOpen(true)}>
        관심 없는 공고예요
      </button>
    );
  }
  return (
    <div role="group" aria-label="관심 없는 이유">
      <p className="font-semibold">이유를 고르면 다음 추천에 반영할게요</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {REASONS.map((r) => (
          <button key={r} className="btn" disabled={busy} onClick={() => run(() => send(`/users/${user}/runs/${runId}/decline`, { reason: r }))}>
            {r}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className="mt-2 text-ask-ink">
          {error}
        </p>
      )}
    </div>
  );
}

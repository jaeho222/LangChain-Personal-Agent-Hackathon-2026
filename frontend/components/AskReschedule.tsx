"use client";

import Link from "next/link";
import { send, type Run } from "@/lib/api";
import { useSend } from "./useSend";

/** 답을 기다리는 조정안이 이미 있으면 새로 부탁하지 않고 그쪽으로 보낸다. */
export default function AskReschedule({ user, opportunityId, runs }: { user: string; opportunityId: string; runs: Run[] }) {
  const { busy, error, run } = useSend();
  const open = runs.find((r) => r.event_type === "PLAN_OVERDUE" && r.posting.opportunity_id === opportunityId && r.status !== "done");
  if (open) {
    return (
      <Link href={`/${user}/runs/${open.id}`} className="btn mt-3 inline-flex items-center">
        {open.status === "waiting_approval" ? "조정안 보고 답하기" : "조정안을 만드는 중이에요"}
      </Link>
    );
  }
  return (
    <>
      <button className="btn mt-3" disabled={busy} onClick={() => run(() => send(`/users/${user}/plans/${opportunityId}/reschedule`))}>
        러비에게 조정안 받기
      </button>
      {error && (
        <p role="alert" className="mt-2 text-[14px] text-ask-ink">
          {error}
        </p>
      )}
    </>
  );
}

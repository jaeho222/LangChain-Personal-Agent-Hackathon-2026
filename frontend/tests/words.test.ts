import assert from "node:assert/strict";
import { test } from "node:test";
import { cloverLabel, daysLeft, dollars, duration, stepLine, verdict } from "../lib/words.ts";

test("남은 날은 한국 날짜로 센다", () => {
  const now = "2026-11-19T01:00:00Z"; // 한국 시각 19일 10시
  assert.equal(daysLeft("2026-11-28T23:59:00+09:00", now), "9일 남음");
  assert.equal(daysLeft("2026-11-19", now), "오늘 마감");
  assert.equal(daysLeft("2026-11-18", now), "마감됨");
  assert.equal(daysLeft(null, now), "상시 모집");
  assert.equal(daysLeft("2026-11-20", "2026-11-19T16:00:00Z"), "오늘 마감"); // UTC로는 아직 19일
});

test("상태가 판단보다 먼저다", () => {
  assert.equal(verdict({ status: "waiting_approval", decision: null }).word, "답을 기다려요");
  assert.equal(verdict({ status: "done", decision: "silent" }).tone, "quiet");
  assert.equal(verdict({ status: "failed", decision: null }).tone, "ask");
});

test("클로버를 읽어 주는 말", () => {
  const checks = [
    { key: "goal", label: "목표", status: "yes", note: "" },
    { key: "schedule", label: "일정", status: "unknown", note: "" },
  ] as never;
  assert.equal(cloverLabel(checks), "목표 맞음, 일정 확인 필요");
  assert.equal(cloverLabel([]), "아직 대조하지 않았어요");
});

test("도구 결과 한 줄과 숫자 표기", () => {
  const step = (name: string, result: unknown, ok = true) => ({ name, ok, detail: { result } }) as never;
  assert.equal(stepLine(step("check_eligibility", { status: "ineligible", failed: ["마감 경과"] })), "맞지 않음: 마감 경과");
  assert.equal(stepLine(step("check_schedule", { status: "conflict" })), "참여 기간과 겹침");
  assert.equal(stepLine({ name: "add_application", ok: false, detail: { reason: "승인이 필요해요" } } as never), "승인이 필요해요");
  assert.equal(duration(950), "950ms");
  assert.equal(duration(1450), "1.4초");
  assert.equal(dollars(0), "$0");
  assert.equal(dollars(0.01234), "$0.0123");
});

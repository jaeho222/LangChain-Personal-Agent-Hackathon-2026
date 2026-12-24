import assert from "node:assert/strict";
import { test } from "node:test";
import { entries, monthGrid, shiftMonth } from "../lib/calendar.ts";

const posting = (id: string, deadline: string | null) => ({ opportunity_id: id, title: id, organization: "기관", deadline }) as never;
const step = (id: number, date: string, fixed = false) => ({ id, date, text: `할 일 ${id}`, done: false, fixed, overdue: false });

test("한 달은 일요일부터 시작하고 일곱 칸씩 떨어진다", () => {
  const nov = monthGrid("2026-11"); // 11월 1일은 일요일
  assert.equal(nov[0], "2026-11-01");
  assert.equal(nov.filter(Boolean).length, 30);
  const dec = monthGrid("2026-12"); // 12월 1일은 화요일
  assert.deepEqual(dec.slice(0, 3), [null, null, "2026-12-01"]);
  assert.equal(dec.length % 7, 0);
  assert.equal(monthGrid("2028-02").filter(Boolean).length, 29);
});

test("달을 넘기면 해도 바뀐다", () => {
  assert.equal(shiftMonth("2026-12", 1), "2027-01");
  assert.equal(shiftMonth("2027-01", -1), "2026-12");
});

test("준비 일정이 있는 공고는 마감을 따로 넣지 않고, 같은 공고는 한 번만 넣는다", () => {
  const list = entries({
    plans: [{ posting: posting("A", "2026-11-28T23:59:00+09:00"), steps: [step(2, "2026-11-28", true), step(1, "2026-11-27")] }],
    watchlist: [posting("A", "2026-11-28T23:59:00+09:00"), posting("B", "2026-11-20"), posting("C", null)],
    applications: [posting("B", "2026-11-20")],
  });
  assert.deepEqual(
    list.map((e) => e.key),
    ["deadline-B", "step-1", "step-2"],
  );
});

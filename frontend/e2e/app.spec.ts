import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

type Run = { id: string; event_id: string; status: string };

/** 데모를 처음으로 되돌리고, 미리 온 소식 5건이 처리될 때까지 기다린다. */
async function reset(page: Page) {
  expect((await page.request.post("/api/demo/reset", { data: {} })).status()).toBe(204);
  for (const user of ["U01", "U02", "U03"]) await settled(page, user);
}

async function settled(page: Page, user: string): Promise<Run[]> {
  let runs: Run[] = [];
  await expect
    .poll(async () => {
      runs = (await (await page.request.get(`/api/users/${user}/desk`)).json()).runs;
      return runs.length > 0 && runs.every((r) => !["queued", "running"].includes(r.status));
    })
    .toBe(true);
  return runs;
}

async function clean(page: Page) {
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
}

test.beforeEach(async ({ page }) => reset(page));

for (const colorScheme of ["light", "dark"] as const) {
  test(`모든 화면의 접근성과 가로 넘침 (${colorScheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme });
    const run = (await settled(page, "U01")).find((r) => r.event_id === "E02")!;
    for (const path of ["/U01", "/U03", "/U01/log", "/U01/plan", "/U02/me", `/U01/runs/${run.id}`, "/ops", "/U99", "/U01/none"]) {
      await page.goto(path);
      await expect(page.getByRole("heading").first()).toBeVisible();
      await clean(page);
    }
  });
}

test("같은 공고라도 사람마다 다르게 판단한다", async ({ page }) => {
  await page.goto("/U01");
  await expect(page.getByRole("link", { name: "바뀌는 내용 보고 답하기" })).toBeVisible();
  await page.goto("/U02");
  await expect(page.getByText("교환학생 일정").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "지금 답하실 일은 없어요" })).toBeVisible();
  await page.goto("/U03");
  await expect(page.getByRole("heading", { name: /학부 2·3학년/ })).toBeVisible();
});

test("바뀌는 것을 먼저 보고, 고쳐서 승인하면 고친 내용이 저장된다", async ({ page }) => {
  await page.goto("/U01");
  await page.getByRole("link", { name: "바뀌는 내용 보고 답하기" }).click();
  await expect(page.getByRole("heading", { name: "승인하면 이렇게 바뀌어요" })).toBeVisible();
  await page.getByRole("button", { name: "내용 고치기" }).click();
  await page.getByRole("textbox", { name: "저장될 내용" }).fill("Photoshop으로 만든 나의 초안");
  await expect(page.getByText("프로필에 없는 역량이 적혀 있어요: Photoshop")).toBeVisible();
  await page.getByRole("button", { name: "고친 내용으로 승인하기" }).click();
  await expect(page.getByRole("heading", { name: /승인한 대로 저장했어요/ })).toBeVisible();
  await expect(page.getByText("고쳐서 승인함", { exact: true })).toBeVisible();
  await expect(page.getByText("저장해 둔 지점부터 이어서 실행했어요")).toBeVisible();
  await clean(page);
  const file = await page.request.get((await page.getByRole("link", { name: "문서 내려받기" }).getAttribute("href"))!);
  expect(await file.text()).toBe("Photoshop으로 만든 나의 초안");
});

test("거절하면 저장하지 않고 이유를 남긴다", async ({ page }) => {
  await page.goto("/U01");
  await page.getByRole("link", { name: "바뀌는 내용 보고 답하기" }).click();
  await page.getByRole("button", { name: "거절하기" }).click();
  await page.getByRole("radio", { name: "분야가 안 맞아요" }).check();
  await page.getByRole("button", { name: "저장하지 않고 거절하기" }).click();
  await expect(page.getByRole("heading", { name: /거절해서 저장하지 않았어요/ })).toBeVisible();
  await expect(page.getByText("관심 없다고 답하셨어요").first()).toBeVisible();
  const desk = await (await page.request.get("/api/users/U01/desk")).json();
  expect(desk.documents).toEqual([]);
});

test("모르는 학년을 채우면 러비가 그 공고를 다시 본다", async ({ page }) => {
  await page.goto("/U03");
  await page.getByRole("link", { name: "내 정보에서 채우기" }).click();
  await page.getByLabel("학년").selectOption("3");
  await page.getByRole("button", { name: "저장하기" }).click();
  await page.getByRole("link", { name: "지켜보기" }).click();
  await expect(page.getByText("바뀐 프로필로 다시 보니").first()).toBeVisible();
});

test("마감 소식에서 일정을 승인하고, 달력에서 체크하고, 밀린 것은 조정안을 받는다", async ({ page }) => {
  await page.request.post("/api/events", { data: { event_id: "E08" } });
  const run = (await settled(page, "U01")).find((r) => r.event_id === "E08")!;
  await page.goto(`/U01/runs/${run.id}`);
  await page.getByRole("button", { name: "승인하고 저장하기" }).click();
  await expect(page.getByRole("heading", { name: /승인한 대로 저장했어요/ })).toBeVisible();

  await page.goto("/U01/plan");
  const first = page.getByRole("checkbox").first();
  await first.click();
  await expect(first).toBeChecked();
  await clean(page);
  await first.click();
  await expect(first).not.toBeChecked();

  await page.request.post("/api/events", { data: { event_id: "D01" } });
  const late = (await settled(page, "U01")).find((r) => r.event_id === "D01")!;
  await page.goto(`/U01/runs/${late.id}`);
  await expect(page.getByRole("cell", { name: "옮김" }).first()).toBeVisible();
  await clean(page);
});

test("소식을 보내면 화면이 스스로 바뀐다", async ({ page }) => {
  await page.goto("/ops");
  await page.getByRole("button", { name: "다음 소식 보내기" }).click();
  await expect(page.getByRole("link", { name: "알렸어요" })).toBeVisible();
  await page.goto("/U01");
  await page.request.post("/api/events", { data: { event_id: "E08" } });
  await expect(page.getByRole("status").getByText("소식이 왔어요")).toBeVisible({ timeout: 20_000 });
});

test("다른 사이트에서 온 승인 요청은 받지 않는다", async ({ page }) => {
  const res = await page.request.post("/api/demo/reset", { data: {}, headers: { "sec-fetch-site": "cross-site" } });
  expect(res.status()).toBe(403);
});

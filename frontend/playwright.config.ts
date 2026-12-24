import { defineConfig, devices } from "@playwright/test";

// 앱은 docker compose로 먼저 띄워 둔다. 테스트가 데모 상태를 바꾸므로 한 번에 하나씩 돌린다.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    // 이미 설치된 크로미움을 쓰려면 CHROMIUM_PATH에 경로를 넣는다.
    launchOptions: { executablePath: process.env.CHROMIUM_PATH },
  },
  projects: [
    { name: "desktop", use: devices["Desktop Chrome"] },
    { name: "mobile", use: devices["Pixel 7"] },
  ],
});

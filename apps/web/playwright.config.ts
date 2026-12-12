import { defineConfig, devices } from "@playwright/test";

// Browser tests (T-030). The web app runs against a fake API (tests/fake-api.mjs);
// the embed tests answer /v1 requests in the browser with page.route, so no test
// reaches the real API, the database or an AI provider.
const WEB_PORT = 3100;
const FAKE_API_PORT = 3101;

export default defineConfig({
  testDir: "tests",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "node tests/fake-api.mjs",
      url: `http://127.0.0.1:${FAKE_API_PORT}/ready`,
      env: { FAKE_API_PORT: String(FAKE_API_PORT) },
      reuseExistingServer: false,
    },
    {
      command: `npx next dev --hostname 127.0.0.1 --port ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}/`,
      timeout: 180_000,
      reuseExistingServer: false,
      env: {
        API_URL: `http://127.0.0.1:${FAKE_API_PORT}`,
        // Cloudflare's documented test site key; the tests replace the Turnstile script anyway.
        TURNSTILE_SITE_KEY: "1x00000000000000000000AA",
        // Not the default (500), so the tests prove the limit comes from configuration.
        QUESTION_MAX_CHARS: "120",
        // T-034: not the defaults (5, 10, 40, 100, 6000, 24), so the /try tests prove the
        // trial limits come from configuration.
        SBX_MAX_FILES: "4",
        SBX_MAX_FILE_MB: "2",
        SBX_MAX_PAGES_PER_FILE: "30",
        SBX_MAX_PAGES_TOTAL: "90",
        SBX_MAX_CHARS_PER_PAGE: "5000",
        SBX_TTL_HOURS: "12",
      },
    },
  ],
});

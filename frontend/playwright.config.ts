import { defineConfig } from "@playwright/test";
import process from "node:process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
const cached = join(
  homedir(),
  "Library/Caches/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-mac-arm64/chrome-headless-shell",
);
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 40000,
  outputDir: "../runtime/browser-results",
  use: {
    baseURL: "http://127.0.0.1:8766",
    viewport: { width: 1440, height: 960 },
    launchOptions: {
      executablePath:
        process.env.MULTITURNLENS_CHROME || process.env.AGENTLENS_CHROME ||
        (existsSync(cached) ? cached : undefined),
    },
  },
  webServer: {
    command:
      "../.venv/bin/python -m uvicorn backend.app:app --app-dir .. --host 127.0.0.1 --port 8766",
    url: "http://127.0.0.1:8766/api/projects",
    reuseExistingServer: false,
    env: {
      MULTITURNLENS_DB: join(
        process.cwd(),
        "../runtime/qa-" + Date.now() + ".sqlite",
      ),
      MULTITURNLENS_TOTAL_CNY: "0",
    },
  },
});

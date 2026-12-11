import { defineConfig } from '@playwright/test';
import fs from 'node:fs';

// Uses the Chrome already on this machine (Playwright's own browser download isn't needed).
const chrome = ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].find(p => fs.existsSync(p));

export default defineConfig({
  testDir: 'e2e',
  timeout: 90_000,
  use: {
    baseURL: 'http://localhost:5173',
    viewport: { width: 1440, height: 900 },
    launchOptions: { executablePath: chrome, args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'] },
  },
  // Start the lab if it isn't already running.
  webServer: { command: 'node scripts/dev.mjs', url: 'http://localhost:5173/api/health', reuseExistingServer: true, timeout: 60_000 },
});

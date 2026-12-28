import { defineConfig } from '@playwright/test'

const apiPort = process.env.APIWATCH_E2E_API_PORT || '8001'
const frontendPort = process.env.APIWATCH_E2E_FRONTEND_PORT || '5174'
const apiOrigin = `http://127.0.0.1:${apiPort}`
const frontendOrigin = `http://127.0.0.1:${frontendPort}`

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  use: {
    baseURL: frontendOrigin,
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `.venv\\Scripts\\python.exe -m uvicorn tests.e2e_server:app --host 127.0.0.1 --port ${apiPort}`,
      cwd: '..',
      url: `${apiOrigin}/health`,
      name: 'Controlled API',
      env: { APIWATCH_E2E_MAIL_ORIGIN: frontendOrigin },
    },
    {
      command: `npm run dev -- --mode demo --port ${frontendPort} --strictPort --bypass-lock`,
      url: frontendOrigin,
      env: { APIWATCH_API_ORIGIN: apiOrigin },
      name: 'Frontend',
    },
  ],
})

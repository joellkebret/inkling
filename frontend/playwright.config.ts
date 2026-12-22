import { defineConfig } from '@playwright/test'
import process from 'node:process'

const python = process.platform === 'win32' ? '.\\.venv\\Scripts\\python.exe' : '.venv/bin/python'

export default defineConfig({
  testDir: './tests',
  timeout: 40_000,
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:5173',
    channel: process.env.INKLING_BROWSER_CHANNEL || undefined,
  },
  webServer: process.env.INKLING_TEST_EXISTING_SERVER === '1' ? undefined : [
    {
      command: python + ' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --ws-max-size 8192',
      cwd: '../backend',
      url: 'http://127.0.0.1:8000/health',
      reuseExistingServer: false,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5173 --strictPort',
      url: 'http://127.0.0.1:5173',
      env: { VITE_API_URL: 'http://127.0.0.1:8000' },
      reuseExistingServer: false,
    },
  ],
})

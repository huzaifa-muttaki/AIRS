import path from "node:path"
import { defineConfig } from "vitest/config"
import react from "@vitejs/plugin-react"

// Kept separate from vite.config.ts so the app build config stays
// untouched. Behaviour-focused component tests only — the most
// important user flows (auth gating, deployment-verdict rendering,
// analysis progress/failed/cancel states, API error translation).
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
  },
})

/**
 * Central read of build-time env vars. Nothing else in the app should
 * touch `import.meta.env` directly — that keeps the eventual switch from
 * mock services to a real API to a one-file change.
 */
export const env = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL ?? "",
  mockLatencyMs: Number(import.meta.env.VITE_MOCK_LATENCY_MS ?? 400),
} as const

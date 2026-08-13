/**
 * Central read of build-time env vars. Nothing else in the app should
 * touch `import.meta.env` directly.
 */
export const env = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL ?? "",
} as const

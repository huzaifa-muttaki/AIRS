/**
 * Central read of build-time env vars. Nothing else in the app should
 * touch `import.meta.env` directly.
 */
export const env = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL ?? "",
  // Google OAuth Client ID — public by design, safe to embed in frontend
  // code (this is how Google Identity Services is meant to be used).
  // Undefined means the Google sign-in button simply doesn't render.
  googleClientId: import.meta.env.VITE_GOOGLE_CLIENT_ID,
} as const

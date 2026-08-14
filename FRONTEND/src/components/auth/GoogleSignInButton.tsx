import { useEffect, useRef } from "react"

import { env } from "@/config/env"

/** Minimal ambient typing for the one Google Identity Services surface
 * this app actually uses — not a full SDK type package, just what's called. */
declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize: (config: {
            client_id: string
            callback: (response: { credential: string }) => void
          }) => void
          renderButton: (parent: HTMLElement, options: Record<string, unknown>) => void
        }
      }
    }
  }
}

const GSI_SCRIPT_SRC = "https://accounts.google.com/gsi/client"

function loadGoogleScript(): Promise<void> {
  if (window.google?.accounts?.id) return Promise.resolve()
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${GSI_SCRIPT_SRC}"]`)
    if (existing) {
      existing.addEventListener("load", () => resolve())
      existing.addEventListener("error", () => reject(new Error("Failed to load Google Identity Services")))
      return
    }
    const script = document.createElement("script")
    script.src = GSI_SCRIPT_SRC
    script.async = true
    script.defer = true
    script.onload = () => resolve()
    script.onerror = () => reject(new Error("Failed to load Google Identity Services"))
    document.head.appendChild(script)
  })
}

/**
 * Renders Google's own "Sign in with Google" button via Google Identity
 * Services (loaded on demand, not bundled) and hands the resulting signed
 * ID token to `onCredential` — the caller POSTs it to `/auth/google`.
 * Renders nothing if `VITE_GOOGLE_CLIENT_ID` isn't configured, rather
 * than showing a broken button.
 */
export function GoogleSignInButton({ onCredential }: { onCredential: (idToken: string) => void }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const clientId = env.googleClientId

  useEffect(() => {
    if (!clientId || !containerRef.current) return
    let cancelled = false

    loadGoogleScript()
      .then(() => {
        if (cancelled || !window.google || !containerRef.current) return
        window.google.accounts.id.initialize({
          client_id: clientId,
          callback: (response) => onCredential(response.credential),
        })
        window.google.accounts.id.renderButton(containerRef.current, {
          theme: "outline",
          size: "large",
          width: 320,
        })
      })
      .catch(() => {
        // Script failed to load (offline, blocked, etc.) — the container
        // just stays empty rather than showing a broken/dead button.
      })

    return () => {
      cancelled = true
    }
  }, [clientId, onCredential])

  if (!clientId) return null

  return <div ref={containerRef} />
}

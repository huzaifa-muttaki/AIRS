import { useEffect, useRef } from "react"

import { env } from "@/config/env"
import { cn } from "@/lib/utils"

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
 *
 * Styling note: GIS's `renderButton` deliberately does not allow full
 * arbitrary CSS control of its output (an anti-phishing measure on
 * Google's part, not an oversight) — it only exposes `theme`/`size`/
 * `shape`/`width`. Rather than intercepting/faking the real button's
 * click (fragile, and not verifiable without a live browser session),
 * this wraps Google's real, fully accessible, unmodified button in an
 * AIRS-styled frame: matching border/background tokens, radius, and a
 * real hover/focus treatment on the frame. `focus-within` reliably
 * shows the focus ring even though the actual focusable element is
 * inside Google's iframe. `theme="filled_black"` + `shape="rectangular"`
 * + `size="large"` (40px, matching Button's default h-10) are the
 * closest visual match GIS's own API allows for AIRS's dark theme.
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
          type: "standard",
          theme: "filled_black",
          size: "large",
          shape: "rectangular",
          logo_alignment: "left",
          width: 336,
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

  return (
    <div
      className={cn(
        "flex justify-center overflow-hidden rounded-lg border border-input bg-input/30 shadow-sm",
        "transition-colors duration-150",
        "hover:border-ring/50 hover:bg-input/50",
        "active:bg-input/60",
        "focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/50"
      )}
    >
      <div ref={containerRef} />
    </div>
  )
}

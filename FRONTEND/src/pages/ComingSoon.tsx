import { Sparkles } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { EmptyState } from "@/components/common/EmptyState"

/** Shared destination for account-menu items with no backend support yet
 * (billing, usage, exports, support) — an honest "not built yet" state
 * instead of a dead button, reused across all four rather than one page
 * each. */
export function ComingSoon({ title, description }: { title: string; description: string }) {
  return (
    <AppShell title={title}>
      <EmptyState icon={Sparkles} title="Coming soon" description={description} />
    </AppShell>
  )
}

export default ComingSoon

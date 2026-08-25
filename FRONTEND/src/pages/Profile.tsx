import { Mail, ShieldQuestion, User as UserIcon } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Reveal } from "@/components/motion/Reveal"
import { useAuth } from "@/context/AuthContext"

/** A field the current API doesn't return — shown honestly as
 * unavailable rather than invented. See BACKEND `UserOut` (only
 * exposes id/name/initials/email/role) for why. */
function UnavailableField({ label }: { label: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="text-sm text-muted-foreground/60 italic">Not available</span>
    </div>
  )
}

/**
 * Read-only identity page — who you are, not account configuration.
 * Editable fields and integrations/notifications/API access live in
 * Settings; this page deliberately doesn't duplicate them.
 */
export default function Profile() {
  const { user, isLoading } = useAuth()

  return (
    <AppShell title="Profile" description="Your AIRS account identity">
      <Reveal className="mx-auto flex max-w-2xl flex-col gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Identity</CardTitle>
            <CardDescription>Information associated with your AIRS account</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-6">
            <div className="flex items-center gap-4">
              <Avatar className="size-16">
                <AvatarFallback className="bg-secondary text-lg text-foreground">
                  {isLoading || !user ? "…" : user.initials}
                </AvatarFallback>
              </Avatar>
              <div className="flex flex-col">
                <span className="text-base font-medium text-foreground">
                  {isLoading || !user ? "Loading…" : user.name}
                </span>
                <span className="text-sm text-muted-foreground">{user?.role}</span>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
              <div className="flex flex-col gap-1.5">
                <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                  <UserIcon className="size-3.5" /> Full name
                </span>
                <span className="text-sm text-foreground">{user?.name ?? "—"}</span>
              </div>

              <div className="flex flex-col gap-1.5">
                <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                  <Mail className="size-3.5" /> Email
                </span>
                <span className="text-sm text-foreground">{user?.email ?? "—"}</span>
              </div>

              <div className="flex flex-col gap-1.5">
                <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                  <ShieldQuestion className="size-3.5" /> Role
                </span>
                <span className="text-sm text-foreground">{user?.role ?? "—"}</span>
              </div>

              <UnavailableField label="Account created" />
              <UnavailableField label="Authentication method" />
            </div>
          </CardContent>
        </Card>
      </Reveal>
    </AppShell>
  )
}

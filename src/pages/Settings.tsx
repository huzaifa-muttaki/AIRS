import { GitFork, KeyRound, Bell, Building2 } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { Reveal } from "@/components/motion/Reveal"
import { useAuth } from "@/context/AuthContext"

export default function Settings() {
  const { user } = useAuth()

  return (
    <AppShell title="Settings" description="Manage your account, integrations, and preferences">
      <Reveal className="mx-auto flex max-w-3xl flex-col gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Profile</CardTitle>
            <CardDescription>Your account information</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            <div className="flex items-center gap-4">
              <Avatar className="size-14">
                <AvatarFallback className="bg-secondary text-base text-foreground">
                  {user?.initials ?? "…"}
                </AvatarFallback>
              </Avatar>
              <div className="flex flex-col">
                <span className="text-sm font-medium text-foreground">{user?.name}</span>
                <span className="text-xs text-muted-foreground">{user?.role}</span>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="name">Full name</Label>
                <Input id="name" defaultValue={user?.name} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="settings-email">Email</Label>
                <Input id="settings-email" defaultValue={user?.email} />
              </div>
            </div>
            <div>
              <Button size="sm">Save changes</Button>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-row items-center gap-2.5 space-y-0">
            <GitFork className="size-4 text-muted-foreground" />
            <div className="flex flex-col gap-0.5">
              <CardTitle>Connected Integrations</CardTitle>
              <CardDescription>Repositories and services linked to AIRS</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="flex flex-col divide-y divide-border">
            {[
              { name: "GitHub", detail: "airslabs organization · 5 repositories", connected: true },
              { name: "Docker Hub", detail: "Container registry for sandbox images", connected: true },
              { name: "Slack", detail: "Analysis completion notifications", connected: false },
            ].map((integration) => (
              <div key={integration.name} className="flex items-center justify-between py-3.5 first:pt-0 last:pb-0">
                <div className="flex flex-col gap-0.5">
                  <span className="text-sm font-medium text-foreground">{integration.name}</span>
                  <span className="text-xs text-muted-foreground">{integration.detail}</span>
                </div>
                {integration.connected ? (
                  <Badge variant="success">Connected</Badge>
                ) : (
                  <Button variant="outline" size="sm">
                    Connect
                  </Button>
                )}
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-row items-center gap-2.5 space-y-0">
            <Bell className="size-4 text-muted-foreground" />
            <div className="flex flex-col gap-0.5">
              <CardTitle>Notifications</CardTitle>
              <CardDescription>Choose what AIRS should notify you about</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="flex flex-col divide-y divide-border">
            {[
              "Analysis completed",
              "Critical security findings",
              "Weekly readiness digest",
            ].map((label) => (
              <label key={label} className="flex items-center justify-between py-3 first:pt-0 last:pb-0">
                <span className="text-sm text-foreground">{label}</span>
                <input type="checkbox" defaultChecked className="size-4 rounded border-border accent-primary" />
              </label>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-row items-center gap-2.5 space-y-0">
            <KeyRound className="size-4 text-muted-foreground" />
            <div className="flex flex-col gap-0.5">
              <CardTitle>API Access</CardTitle>
              <CardDescription>Programmatic access for CI/CD pipelines</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="flex items-center justify-between gap-3">
            <Input readOnly value="airs_live_sk_••••••••••••••••7f2a" className="font-mono text-xs" />
            <Button variant="outline" size="sm">
              Regenerate
            </Button>
          </CardContent>
        </Card>

        <Separator />

        <div className="flex items-center gap-2.5 text-xs text-muted-foreground">
          <Building2 className="size-3.5" />
          AIRS Prototype · Final Year Engineering Project · v0.1.0
        </div>
      </Reveal>
    </AppShell>
  )
}

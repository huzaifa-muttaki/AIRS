import type { ReactNode } from "react"
import { Bell, Search, Menu } from "lucide-react"

import { Input } from "@/components/ui/input"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { AccountMenu } from "@/components/layout/AccountMenu"
import { useAuth } from "@/context/AuthContext"

export function Header({
  title,
  description,
  action,
  onMenuClick,
}: {
  title: string
  description?: string
  action?: ReactNode
  onMenuClick?: () => void
}) {
  const { user } = useAuth()

  return (
    <header className="sticky top-0 z-30 flex flex-col gap-4 border-b border-border bg-background/80 px-4 py-4 backdrop-blur-md sm:px-6 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-center gap-3">
        <Button
          variant="ghost"
          size="icon"
          className="shrink-0 lg:hidden"
          onClick={onMenuClick}
          aria-label="Open navigation"
        >
          <Menu className="size-5" />
        </Button>
        <div className="flex flex-col gap-0.5">
          <h1 className="text-lg font-semibold tracking-tight text-foreground">{title}</h1>
          {description && <p className="text-sm text-muted-foreground">{description}</p>}
        </div>
      </div>

      <div className="flex items-center gap-3">
        <div className="relative hidden md:block">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search projects, reports…"
            className="w-72 bg-secondary/30 pl-9"
          />
        </div>

        {action}

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button className="relative flex size-10 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-secondary/50 hover:text-foreground">
              <Bell className="size-4.5" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-80">
            <DropdownMenuLabel>Notifications</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <div className="px-2 py-6 text-center text-sm text-muted-foreground">
              No notifications yet
            </div>
          </DropdownMenuContent>
        </DropdownMenu>

        <AccountMenu
          trigger={
            <button className="rounded-full outline-none ring-offset-2 ring-offset-background transition-shadow duration-150 hover:ring-2 hover:ring-border focus-visible:ring-2 focus-visible:ring-ring">
              <Avatar className="size-9">
                <AvatarFallback className="bg-secondary text-foreground">
                  {user?.initials ?? "…"}
                </AvatarFallback>
              </Avatar>
            </button>
          }
        />
      </div>
    </header>
  )
}

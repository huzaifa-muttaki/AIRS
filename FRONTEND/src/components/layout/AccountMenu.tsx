import type { ReactNode } from "react"
import { useNavigate } from "react-router-dom"
import { User, Settings, LogOut } from "lucide-react"

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useAuth } from "@/context/AuthContext"

/** Kept deliberately short — identity + navigation only. Billing/Usage/
 * Data & Exports/Help & Support are real routes (see App.tsx) but not
 * surfaced here; this menu isn't the place for placeholder destinations. */
const MENU_ITEMS = [
  { label: "Profile", icon: User, to: "/profile" },
  { label: "Settings", icon: Settings, to: "/settings" },
] as const

/**
 * The one account menu in the app — used as the dropdown for both the
 * Sidebar's bottom user row and the Header's avatar, so item list and
 * behavior never drift between the two entry points.
 */
export function AccountMenu({
  trigger,
  align = "end",
}: {
  trigger: ReactNode
  align?: "start" | "end"
}) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  function handleLogout() {
    logout().finally(() => navigate("/login"))
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent align={align} className="w-60">
        <DropdownMenuLabel className="flex flex-col gap-0.5">
          <span className="text-sm font-medium text-foreground">{user?.name ?? "…"}</span>
          <span className="text-xs font-normal text-muted-foreground">{user?.role}</span>
          {user?.email && (
            <span className="text-xs font-normal text-muted-foreground/70">{user.email}</span>
          )}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {MENU_ITEMS.map((item) => (
          <DropdownMenuItem
            key={item.label}
            onSelect={() => navigate(item.to)}
          >
            <item.icon /> {item.label}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={handleLogout}
          className="text-destructive focus:text-destructive"
        >
          <LogOut /> Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

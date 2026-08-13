import type { ReactNode } from "react"
import { useNavigate } from "react-router-dom"
import {
  User,
  Settings,
  CreditCard,
  BarChart3,
  Download,
  HelpCircle,
  LogOut,
} from "lucide-react"

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useAuth } from "@/context/AuthContext"

const MENU_ITEMS = [
  { label: "Profile", icon: User, to: undefined },
  { label: "Settings", icon: Settings, to: "/settings" },
  { label: "Billing", icon: CreditCard, to: undefined },
  { label: "Usage", icon: BarChart3, to: undefined },
  { label: "Data & Exports", icon: Download, to: undefined },
  { label: "Help & Support", icon: HelpCircle, to: undefined },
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
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {MENU_ITEMS.map((item) => (
          <DropdownMenuItem
            key={item.label}
            onSelect={() => item.to && navigate(item.to)}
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

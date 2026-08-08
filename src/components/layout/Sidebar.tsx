import { NavLink } from "react-router-dom"
import {
  LayoutDashboard,
  FolderKanban,
  FileText,
  ScanSearch,
  History,
  Settings,
  ShieldCheck,
  ChevronsUpDown,
} from "lucide-react"

import { cn } from "@/lib/utils"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuth } from "@/context/AuthContext"

const NAV_ITEMS = [
  { label: "Dashboard", to: "/", icon: LayoutDashboard },
  { label: "Projects", to: "/upload", icon: FolderKanban },
  { label: "Reports", to: "/report", icon: FileText },
  { label: "Analysis", to: "/metrics", icon: ScanSearch },
  { label: "History", to: "/history", icon: History },
  { label: "Settings", to: "/settings", icon: Settings },
]

export function Sidebar() {
  const { user, isLoading } = useAuth()

  return (
    <aside className="flex h-svh w-64 shrink-0 flex-col border-r border-sidebar-border bg-sidebar">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <div className="flex size-8 items-center justify-center rounded-lg bg-primary/15 text-primary glow-primary">
          <ShieldCheck className="size-4.5" />
        </div>
        <div className="flex flex-col leading-none">
          <span className="text-sm font-semibold tracking-tight text-foreground">AIRS</span>
          <span className="text-[11px] text-muted-foreground">Reliability System</span>
        </div>
      </div>

      <nav className="flex flex-1 flex-col gap-0.5 px-3 py-2">
        {NAV_ITEMS.map((item) => (
          <NavLink
            key={item.label}
            to={item.to}
            end={item.to === "/"}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                isActive
                  ? "bg-primary/12 text-primary"
                  : "text-sidebar-foreground/70 hover:bg-secondary/40 hover:text-sidebar-foreground"
              )
            }
          >
            <item.icon className="size-4" />
            {item.label}
          </NavLink>
        ))}
      </nav>

      <div className="border-t border-sidebar-border p-3">
        {isLoading || !user ? (
          <div className="flex items-center gap-2.5 px-2 py-2">
            <Skeleton className="size-8 rounded-full" />
            <div className="flex flex-1 flex-col gap-1.5">
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-2.5 w-16" />
            </div>
          </div>
        ) : (
          <button className="flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left transition-colors hover:bg-secondary/40">
            <Avatar className="size-8">
              <AvatarFallback className="bg-primary/15 text-primary">{user.initials}</AvatarFallback>
            </Avatar>
            <div className="flex flex-1 flex-col leading-none">
              <span className="text-sm font-medium text-foreground">{user.name}</span>
              <span className="text-[11px] text-muted-foreground">{user.role}</span>
            </div>
            <ChevronsUpDown className="size-3.5 text-muted-foreground" />
          </button>
        )}
      </div>
    </aside>
  )
}

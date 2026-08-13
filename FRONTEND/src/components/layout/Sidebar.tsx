import type { ReactNode } from "react"
import { NavLink } from "react-router-dom"
import type { LucideIcon } from "lucide-react"
import {
  LayoutDashboard,
  FolderKanban,
  FileText,
  ScanSearch,
  History,
  ShieldCheck,
  ChevronsUpDown,
} from "lucide-react"

import { cn } from "@/lib/utils"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Skeleton } from "@/components/ui/skeleton"
import { Sheet, SheetContent } from "@/components/ui/sheet"
import { AccountMenu } from "@/components/layout/AccountMenu"
import { useAuth } from "@/context/AuthContext"

interface NavItem {
  label: string
  to: string
  icon: LucideIcon
}

const NAV_ITEMS: NavItem[] = [
  { label: "Dashboard", to: "/dashboard", icon: LayoutDashboard },
  { label: "Projects", to: "/upload", icon: FolderKanban },
  { label: "Analysis", to: "/metrics", icon: ScanSearch },
  { label: "Reports", to: "/report", icon: FileText },
  { label: "History", to: "/history", icon: History },
]

type Variant = "rail" | "sheet"

function LabelText({ variant, children }: { variant: Variant; children: ReactNode }) {
  return (
    <span
      className={cn(
        "whitespace-nowrap transition-opacity duration-150 motion-reduce:transition-none",
        variant === "rail" ? "opacity-0 group-hover/sidebar:opacity-100" : "opacity-100"
      )}
    >
      {children}
    </span>
  )
}

function SidebarNavLink({
  item,
  variant,
  onNavigate,
}: {
  item: NavItem
  variant: Variant
  onNavigate?: () => void
}) {
  return (
    <NavLink
      to={item.to}
      onClick={onNavigate}
      className={({ isActive }) =>
        cn(
          "flex items-center gap-3 rounded-lg px-3.75 py-2.5 text-sm font-medium transition-colors",
          isActive
            ? "bg-secondary text-foreground"
            : "text-sidebar-foreground/60 hover:bg-secondary/50 hover:text-sidebar-foreground"
        )
      }
    >
      <item.icon className="size-4.5 shrink-0" />
      <LabelText variant={variant}>{item.label}</LabelText>
    </NavLink>
  )
}

function SidebarLogo({ variant }: { variant: Variant }) {
  return (
    <div className="flex items-center gap-3 px-4.5 py-5">
      <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-secondary text-foreground">
        <ShieldCheck className="size-4.5" />
      </div>
      <div className="flex flex-col leading-none">
        <LabelText variant={variant}>
          <span className="text-sm font-semibold tracking-tight text-foreground">AIRS</span>
        </LabelText>
      </div>
    </div>
  )
}

function SidebarUserRow({ variant }: { variant: Variant }) {
  const { user, isLoading } = useAuth()

  if (isLoading || !user) {
    return (
      <div className="flex items-center gap-3 px-3.75 py-2">
        <Skeleton className="size-8 shrink-0 rounded-full" />
        <div className="flex flex-1 flex-col gap-1.5">
          <Skeleton className="h-3 w-24" />
          <Skeleton className="h-2.5 w-16" />
        </div>
      </div>
    )
  }

  return (
    <button className="flex w-full items-center gap-3 rounded-lg px-3.75 py-2 text-left transition-colors hover:bg-secondary/50">
      <Avatar className="size-8 shrink-0">
        <AvatarFallback className="bg-secondary text-foreground">{user.initials}</AvatarFallback>
      </Avatar>
      <div className="flex flex-1 items-center justify-between gap-2 overflow-hidden">
        <LabelText variant={variant}>
          <div className="flex flex-col leading-none">
            <span className="text-sm font-medium text-foreground">{user.name}</span>
            <span className="text-[11px] text-muted-foreground">{user.role}</span>
          </div>
        </LabelText>
        {variant === "rail" && (
          <ChevronsUpDown className="size-3.5 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover/sidebar:opacity-100" />
        )}
        {variant === "sheet" && <ChevronsUpDown className="size-3.5 shrink-0 text-muted-foreground" />}
      </div>
    </button>
  )
}

export function Sidebar({
  mobileOpen,
  onMobileOpenChange,
}: {
  mobileOpen: boolean
  onMobileOpenChange: (open: boolean) => void
}) {
  return (
    <>
      {/* Desktop: fixed rail reserves layout space; inner panel overlays on hover so expansion never shifts main content. */}
      <aside className="relative hidden h-svh w-17 shrink-0 lg:block">
        <div className="group/sidebar absolute inset-y-0 left-0 z-40 flex w-17 flex-col overflow-hidden border-r border-sidebar-border bg-sidebar transition-[width] duration-200 ease-out hover:w-64 motion-reduce:transition-none">
          <SidebarLogo variant="rail" />

          <nav className="flex flex-1 flex-col gap-0.5 px-2.5 py-2">
            {NAV_ITEMS.map((item) => (
              <SidebarNavLink key={item.label} item={item} variant="rail" />
            ))}
          </nav>

          <div className="border-t border-sidebar-border p-2.5">
            <AccountMenu trigger={<SidebarUserRow variant="rail" />} />
          </div>
        </div>
      </aside>

      {/* Mobile: off-canvas sheet with the same nav content. */}
      <Sheet open={mobileOpen} onOpenChange={onMobileOpenChange}>
        <SheetContent side="left" className="lg:hidden">
          <div className="flex h-full flex-col">
            <SidebarLogo variant="sheet" />

            <nav className="flex flex-1 flex-col gap-0.5 px-2.5 py-2">
              {NAV_ITEMS.map((item) => (
                <SidebarNavLink
                  key={item.label}
                  item={item}
                  variant="sheet"
                  onNavigate={() => onMobileOpenChange(false)}
                />
              ))}
            </nav>

            <div className="border-t border-sidebar-border p-2.5">
              <AccountMenu trigger={<SidebarUserRow variant="sheet" />} />
            </div>
          </div>
        </SheetContent>
      </Sheet>
    </>
  )
}

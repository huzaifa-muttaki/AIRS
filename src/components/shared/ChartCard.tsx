import type { ReactNode } from "react"

import { cn } from "@/lib/utils"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"

export function ChartCard({
  title,
  description,
  action,
  children,
  className,
  height = 260,
}: {
  title: string
  description?: string
  action?: ReactNode
  children: ReactNode
  className?: string
  height?: number
}) {
  return (
    <Card className={cn(className)}>
      <CardHeader className="flex-row items-start justify-between gap-2 space-y-0">
        <div className="flex flex-col gap-1">
          <CardTitle className="text-[15px]">{title}</CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </div>
        {action}
      </CardHeader>
      <CardContent className="pt-2" style={{ height, width: "100%" }}>
        {children}
      </CardContent>
    </Card>
  )
}

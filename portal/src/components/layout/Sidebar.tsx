"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"
import {
  LayoutDashboard,
  Bot,
  MessageCircle,
  Book,
  Wrench,
  Plug,
  Database,
  ListChecks,
  Users,
  FlaskConical,
  Activity,
  Webhook,
  KeyRound,
  ScrollText,
} from "lucide-react"
import { AgentSelector } from "@/components/agents/AgentSelector"
import type { FeatureName } from "@/lib/api/meta"
import { useFeatures } from "@/lib/hooks/useFeatures"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { cn } from "@/lib/utils/cn"
import { EVALUATION_READ } from "@/lib/permissions"

const navigationBase: {
  name: string
  href: string
  icon: typeof LayoutDashboard
  feature?: FeatureName
  permission?: string
  anyPermission?: string[]
}[] = [
  {
    name: "Home",
    href: "/home",
    icon: LayoutDashboard,
  },
  {
    name: "Setup",
    href: "/setup",
    icon: ListChecks,
  },
  {
    name: "Team",
    href: "/team",
    icon: Users,
    permission: "org:members",
  },
  {
    name: "Agents",
    href: "/agents",
    icon: Bot,
  },
  {
    name: "Connections",
    href: "/connections",
    icon: Plug,
  },
  {
    name: "Models",
    href: "/models",
    icon: Database,
  },
  {
    name: "Test Agent",
    href: "/test-agent",
    icon: MessageCircle,
  },
  {
    name: "Knowledge",
    href: "/knowledge",
    icon: Book,
  },
  {
    name: "Tools",
    href: "/tools",
    icon: Wrench,
    permission: "tools:view",
  },
  {
    name: "Evaluation",
    href: "/evaluation",
    icon: FlaskConical,
    anyPermission: EVALUATION_READ,
  },
  {
    name: "Monitoring",
    href: "/monitoring",
    icon: Activity,
  },
  {
    name: "Webhooks",
    href: "/settings/webhooks",
    icon: Webhook,
    feature: "webhooks",
    permission: "org:manage",
  },
  {
    name: "API Keys",
    href: "/settings/api-keys",
    icon: KeyRound,
    permission: "org:manage",
  },
  {
    name: "Audit Logs",
    href: "/settings/audit-logs",
    icon: ScrollText,
    permission: "org:manage",
  },
]

export function Sidebar() {
  const pathname = usePathname()
  const { hasPermission, hasAnyPermission } = usePermissions()
  const { isEnabled } = useFeatures()

  const navigation = navigationBase
    .filter((item) => !("feature" in item && item.feature) || isEnabled(item.feature))
    .filter((item) => !item.permission || hasPermission(item.permission))
    .filter((item) => !item.anyPermission || hasAnyPermission(item.anyPermission))

  return (
    <div className="flex h-full w-64 flex-col border-r bg-background">
      {/* Logo */}
      <div className="flex h-16 items-center border-b px-6">
        <Link href="/home" className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Bot className="h-5 w-5" />
          </div>
          <span className="text-lg font-semibold">Apex</span>
        </Link>
      </div>

      {/* Agent Selector */}
      <div className="border-b p-4">
        <AgentSelector />
      </div>

      {/* Navigation */}
      <nav className="flex-1 space-y-1 p-4">
        {navigation.map((item) => {
          const Icon = item.icon
          const isActive = pathname === item.href || pathname?.startsWith(item.href + "/")

          return (
            <Link
              key={item.name}
              href={item.href}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                isActive
                  ? "bg-accent text-accent-foreground"
                  : "text-muted-foreground hover:bg-accent hover:text-accent-foreground"
              )}
            >
              <Icon className="h-5 w-5" />
              {item.name}
            </Link>
          )
        })}
      </nav>
    </div>
  )
}

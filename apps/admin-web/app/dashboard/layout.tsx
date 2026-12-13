import { cookies } from "next/headers"
import { redirect } from "next/navigation"
import { Suspense, type ReactNode } from "react"

import { AdminSessionProvider } from "@/components/admin-session-provider"
import { AppSidebar } from "@/components/app-sidebar"
import { SessionCheckFallback } from "@/components/session-check-fallback"
import { SiteHeader } from "@/components/site-header"
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import type { AdminSessionResponse } from "@/lib/admin-api"
import { adminApiOrigin } from "@/lib/admin-origin"

function isAdminSession(value: unknown): value is AdminSessionResponse {
  if (typeof value !== "object" || value === null) return false
  const record = value as Record<string, unknown>
  const user = record.user
  if (typeof user !== "object" || user === null) return false
  const userRec = user as Record<string, unknown>
  if (
    typeof userRec.id !== "number" ||
    typeof userRec.email !== "string" ||
    userRec.email.length === 0 ||
    typeof userRec.display_name !== "string" ||
    typeof userRec.role !== "string"
  ) {
    return false
  }
  if (record.active_bot_id !== null && typeof record.active_bot_id !== "number") {
    return false
  }
  return Array.isArray(record.bots)
}

async function OwnerDashboard({ children }: { children: ReactNode }) {
  const token = (await cookies()).get("telebot_admin")?.value
  if (!token || !/^[\w-]{43}$/.test(token)) redirect("/login")

  const session = await fetch(`${adminApiOrigin}/api/admin/session`, {
    headers: { Cookie: `telebot_admin=${token}` },
    cache: "no-store",
  }).catch(() => null)
  if (session?.status !== 200) redirect("/login")
  const sessionData: unknown = await session.json().catch(() => null)
  if (!isAdminSession(sessionData)) redirect("/login")

  return (
    <AdminSessionProvider initialSession={sessionData}>
      <SidebarProvider
        style={
          {
            "--sidebar-width": "calc(var(--spacing) * 72)",
            "--header-height": "calc(var(--spacing) * 12)",
          } as React.CSSProperties
        }
      >
        <AppSidebar variant="inset" />
        <SidebarInset>
          <SiteHeader />
          <div className="flex flex-1 flex-col">
            <div className="@container/main flex flex-1 flex-col gap-2">
              {children}
            </div>
          </div>
        </SidebarInset>
      </SidebarProvider>
    </AdminSessionProvider>
  )
}

export default function DashboardLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<SessionCheckFallback />}>
      <OwnerDashboard>{children}</OwnerDashboard>
    </Suspense>
  )
}

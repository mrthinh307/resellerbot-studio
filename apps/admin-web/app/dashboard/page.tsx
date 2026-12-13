"use client"

import Link from "next/link"
import { useState } from "react"
import { ArrowRightIcon, ListChecksIcon } from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { ChartAreaInteractive } from "@/components/chart-area-interactive"
import { DataTable } from "@/components/data-table"
import { useLocale } from "@/components/locale-provider"
import { SectionCards } from "@/components/section-cards"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { setupPath } from "@/lib/admin-navigation"
import { sampleOrders, sourceMessageKeys, type OrderSource, type Source } from "@/lib/dashboard-preview"
import type { MessageKey } from "@/lib/i18n/locale"

const sourceCounts: Record<OrderSource, number> = { supplier: 0, own: 0 }
for (const order of sampleOrders) sourceCounts[order.source]++

function botStatusLabelKey(status: string): MessageKey {
  if (status === "active") return "bots.status.active"
  if (status === "paused") return "bots.status.paused"
  if (status === "error") return "bots.status.error"
  return "bots.status.draft"
}

export default function Page() {
  const { t } = useLocale()
  const { activeBot } = useAdminSession()
  const [source, setSource] = useState<Source>("all")
  const orders = source === "all" ? sampleOrders : sampleOrders.filter((order) => order.source === source)

  return (
    <div className="flex flex-col gap-4 py-4 md:gap-6 md:py-6">
      {activeBot && activeBot.status !== "active" ? (
        <div className="px-4 lg:px-6">
          <Card className="border-primary/30 bg-primary/5">
            <CardContent className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
              <div className="flex items-start gap-3">
                <div className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg border bg-background text-primary">
                  <ListChecksIcon className="size-4.5" />
                </div>
                <div className="flex flex-col gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-foreground">
                      {t("dashboard.setupBannerTitle", { name: activeBot.name })}
                    </span>
                    <Badge variant="secondary">{t(botStatusLabelKey(activeBot.status))}</Badge>
                  </div>
                  <p className="text-sm text-muted-foreground">
                    {t("dashboard.setupBannerDescription", {
                      status: t(botStatusLabelKey(activeBot.status)).toLowerCase(),
                    })}
                  </p>
                </div>
              </div>

              <Button size="sm" className="shrink-0" nativeButton={false} render={<Link href={setupPath} />}>
                {t("dashboard.openSetupGuide")}
                <ArrowRightIcon className="size-3.5" />
              </Button>
            </CardContent>
          </Card>
        </div>
      ) : null}

      <div className="px-4 lg:px-6">
        <AdminNotice>{t("dashboard.sampleData", { source: t(sourceMessageKeys[source]) })}</AdminNotice>
      </div>
      <SectionCards orders={orders} scope={source} />
      <div className="px-4 lg:px-6">
        <ChartAreaInteractive orders={orders} scope={source} />
      </div>
      <DataTable data={orders} sourceCounts={sourceCounts} scope={source} onScopeChange={setSource} />
    </div>
  )
}

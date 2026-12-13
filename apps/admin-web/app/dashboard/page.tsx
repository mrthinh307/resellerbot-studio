"use client"

import { useState } from "react"
import { useLocale } from "@/components/locale-provider"
import { AdminNotice } from "@/components/admin-notice"
import { ChartAreaInteractive } from "@/components/chart-area-interactive"
import { DataTable } from "@/components/data-table"
import { SectionCards } from "@/components/section-cards"

import { sampleOrders, sourceMessageKeys, type OrderSource, type Source } from "@/lib/dashboard-preview"

const sourceCounts: Record<OrderSource, number> = { supplier: 0, own: 0 }
for (const order of sampleOrders) sourceCounts[order.source]++

export default function Page() {
  const { t } = useLocale()
  const [source, setSource] = useState<Source>("all")
  const orders = source === "all" ? sampleOrders : sampleOrders.filter(order => order.source === source)
  return (
    <div className="flex flex-col gap-4 py-4 md:gap-6 md:py-6">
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

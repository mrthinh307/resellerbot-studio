"use client"

import { Badge } from "@/components/ui/badge"
import { useCurrency } from "@/components/currency-provider"
import { useLocale } from "@/components/locale-provider"
import {
  Card,
  CardAction,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { dailyRevenue, daysThisMonth, reportingDay, sourceMessageKeys, totalRevenue, type Order, type Source } from "@/lib/dashboard-preview"

export function SectionCards({ orders, scope }: { orders: Order[], scope: Source }) {
  const { t } = useLocale()
  const { formatPrice } = useCurrency()
  const today = orders.filter(order => order.date === reportingDay)
  const metrics = [
    ["dashboard.paidOrders", today.length, "common.today", "dashboard.paymentsReceivedToday"],
    ["dashboard.awaitingDelivery", orders.filter(order => !order.delivered).length, "common.current", "dashboard.paidOrdersAwaitingFulfillment"],
    ["dashboard.deliveredOrders", today.filter(order => order.delivered).length, "common.today", "dashboard.ordersTodayDelivered"],
  ] as const
  return (
    <div className="grid grid-cols-1 gap-4 px-4 *:data-[slot=card]:bg-linear-to-t *:data-[slot=card]:from-primary/5 *:data-[slot=card]:to-card *:data-[slot=card]:shadow-xs lg:px-6 @xl/main:grid-cols-2 @5xl/main:grid-cols-4 dark:*:data-[slot=card]:bg-card">
      <Card className="@container/card">
        <CardHeader>
          <CardDescription>{t("dashboard.revenue")}</CardDescription>
          <CardAction><Badge variant="outline">{t("common.today")}</Badge></CardAction>
          <CardTitle className="col-span-full text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {formatPrice(today.reduce((sum, order) => sum + order.amount, 0))}
          </CardTitle>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1.5 text-sm">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <span className="text-muted-foreground">{t("dashboard.thisMonth")}</span>
            <span className="font-semibold tabular-nums">{formatPrice(totalRevenue(dailyRevenue(orders, daysThisMonth)))}</span>
          </div>
          <div className="text-muted-foreground">{t(sourceMessageKeys[scope])}</div>
        </CardFooter>
      </Card>
      {metrics.map(([titleKey, value, periodKey, descriptionKey]) => (
        <Card key={titleKey} className="@container/card">
          <CardHeader>
            <CardDescription>{t(titleKey)}</CardDescription>
            <CardTitle className="text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">{value}</CardTitle>
            <CardAction><Badge variant="outline">{t(periodKey)}</Badge></CardAction>
          </CardHeader>
          <CardFooter className="flex-col items-start gap-1.5 text-sm">
            <div className="line-clamp-1 flex gap-2 font-medium">{t(descriptionKey)}</div>
            <div className="text-muted-foreground">{t(sourceMessageKeys[scope])}</div>
          </CardFooter>
        </Card>
      ))}
    </div>
  )
}

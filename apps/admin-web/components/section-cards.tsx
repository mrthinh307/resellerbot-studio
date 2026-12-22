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
import { formatVndString, parseVndBigInt, type OverviewResponse, type OverviewSource } from "@/lib/admin-api"
import { sourceMessageKeys } from "@/lib/dashboard-preview"

export function SectionCards({
  overview,
  scope,
  days,
}: {
  overview: OverviewResponse
  scope: OverviewSource
  days: number
}) {
  const { locale, t } = useLocale()
  const { currency, exchangeRate, formatPrice } = useCurrency()

  const netBig = parseVndBigInt(overview.net_revenue_vnd) ?? BigInt(0)
  const profitBig = parseVndBigInt(overview.gross_profit_vnd) ?? BigInt(0)
  const pendingCount = (overview.order_counts.pending ?? 0) + (overview.order_counts.processing ?? 0)
  const completedCount = overview.order_counts.completed ?? 0
  const periodLabel =
    days === 7
      ? t("dashboard.last7Days")
      : days === 90
        ? t("dashboard.last3Months")
        : t("dashboard.last30Days")

  const showConverted =
    currency !== "VND" && exchangeRate !== null && Number.isSafeInteger(Number(netBig))
  const showConvertedProfit =
    currency !== "VND" && exchangeRate !== null && Number.isSafeInteger(Number(profitBig))

  return (
    <div className="grid grid-cols-1 gap-4 px-4 *:data-[slot=card]:bg-linear-to-t *:data-[slot=card]:from-primary/5 *:data-[slot=card]:to-card *:data-[slot=card]:shadow-xs lg:px-6 @xl/main:grid-cols-2 @5xl/main:grid-cols-4 dark:*:data-[slot=card]:bg-card">
      <Card className="@container/card">
        <CardHeader>
          <CardDescription>{t("dashboard.netRevenue")}</CardDescription>
          <CardAction>
            <Badge variant="outline">{periodLabel}</Badge>
          </CardAction>
          <CardTitle className="col-span-full text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {formatVndString(overview.net_revenue_vnd, locale)}
          </CardTitle>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          {showConverted ? (
            <div className="text-xs text-muted-foreground tabular-nums">
              ≈ {formatPrice(Number(netBig))}
            </div>
          ) : null}
          <div className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
            <span>{t("dashboard.grossLabel", { amount: formatVndString(overview.gross_revenue_vnd, locale) })}</span>
            <span>·</span>
            <span>{t("dashboard.refundedLabel", { amount: formatVndString(overview.refunded_revenue_vnd, locale) })}</span>
          </div>
          <div className="text-xs text-muted-foreground">{t(sourceMessageKeys[scope])}</div>
        </CardFooter>
      </Card>

      <Card className="@container/card">
        <CardHeader>
          <CardDescription>{t("dashboard.grossProfit")}</CardDescription>
          <CardAction>
            {overview.missing_cost_orders > 0 ? (
              <Badge variant="outline" className="border-amber-500/50 text-amber-700 dark:text-amber-400">
                {t("dashboard.missingCostBadge", { count: overview.missing_cost_orders })}
              </Badge>
            ) : (
              <Badge variant="outline">{periodLabel}</Badge>
            )}
          </CardAction>
          <CardTitle className="col-span-full text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {formatVndString(overview.gross_profit_vnd, locale)}
          </CardTitle>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          {showConvertedProfit ? (
            <div className="text-xs text-muted-foreground tabular-nums">
              ≈ {formatPrice(Number(profitBig))}
            </div>
          ) : null}
          <div className="text-xs text-muted-foreground">
            {t("dashboard.actualCostLabel", { amount: formatVndString(overview.actual_cost_vnd, locale) })}
          </div>
          {overview.missing_cost_orders > 0 ? (
            <div className="text-xs text-amber-700 dark:text-amber-400">
              {t("dashboard.missingCostNote", { count: overview.missing_cost_orders })}
            </div>
          ) : (
            <div className="text-xs text-muted-foreground">{t(sourceMessageKeys[scope])}</div>
          )}
        </CardFooter>
      </Card>

      <Card className="@container/card">
        <CardHeader>
          <CardDescription>{t("dashboard.ordersCreated")}</CardDescription>
          <CardTitle className="text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {overview.orders_created_count}
          </CardTitle>
          <CardAction>
            <Badge variant="outline">{periodLabel}</Badge>
          </CardAction>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          <div className="text-xs font-medium">
            {t("dashboard.completedSummary", { count: completedCount })}
          </div>
          <div className="text-xs text-muted-foreground">
            {t("dashboard.refundsInPeriod", { count: overview.refunds_in_period_count })}
          </div>
        </CardFooter>
      </Card>

      <Card className="@container/card">
        <CardHeader>
          <CardDescription>{t("dashboard.awaitingDelivery")}</CardDescription>
          <CardTitle className="text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {pendingCount}
          </CardTitle>
          <CardAction>
            <Badge variant="outline">{t("common.current")}</Badge>
          </CardAction>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          <div className="text-xs font-medium">
            {t("dashboard.pendingBreakdown", {
              pending: overview.order_counts.pending ?? 0,
              processing: overview.order_counts.processing ?? 0,
            })}
          </div>
          <div className="text-xs text-muted-foreground">
            {t("dashboard.failedBreakdown", {
              failed: overview.order_counts.failed ?? 0,
              refunded: overview.order_counts.refunded ?? 0,
            })}
          </div>
        </CardFooter>
      </Card>
    </div>
  )
}

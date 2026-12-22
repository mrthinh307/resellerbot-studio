"use client"

import Link from "next/link"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { AlertTriangleIcon, ArrowRightIcon, ListChecksIcon, RefreshCwIcon } from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { ChartAreaInteractive } from "@/components/chart-area-interactive"
import { DataTable } from "@/components/data-table"
import { useLocale } from "@/components/locale-provider"
import { SectionCards } from "@/components/section-cards"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
  AdminApiError,
  adminErrorText,
  fetchOrders,
  fetchStoreOverview,
  type OrderPage,
  type OverviewHealth,
  type OverviewResponse,
} from "@/lib/admin-api"
import { botSourcePath, customersPath, ordersPath, setupPath } from "@/lib/admin-navigation"
import type { Source } from "@/lib/dashboard-preview"
import type { MessageKey } from "@/lib/i18n/locale"

function botStatusLabelKey(status: string): MessageKey {
  if (status === "active") return "bots.status.active"
  if (status === "paused") return "bots.status.paused"
  if (status === "error") return "bots.status.error"
  return "bots.status.draft"
}

function formatDateInVn(date: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Ho_Chi_Minh",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date)
  const year = parts.find((p) => p.type === "year")?.value ?? "2026"
  const month = parts.find((p) => p.type === "month")?.value ?? "01"
  const day = parts.find((p) => p.type === "day")?.value ?? "01"
  return `${year}-${month}-${day}`
}

function computeDateRange(days: number): { startDate: string; endDate: string } {
  const endStr = formatDateInVn(new Date())
  const endUtc = Date.parse(`${endStr}T00:00:00Z`)
  const startStr = new Date(endUtc - (days - 1) * 86_400_000).toISOString().slice(0, 10)
  return { startDate: startStr, endDate: endStr }
}

function hasHealthAlerts(health: OverviewHealth): boolean {
  return (
    health.ledger_discrepancy_count > 0 ||
    health.paid_unsettled_orders_count > 0 ||
    health.needs_reconciliation_orders_count > 0 ||
    health.expired_lease_jobs_count > 0 ||
    health.needs_attention_jobs_count > 0 ||
    health.expired_reservations_count > 0 ||
    health.pending_bank_reviews_count > 0 ||
    health.missing_owner_alert_target
  )
}

function signInAgain() {
  window.location.replace("/login")
}

export default function Page() {
  const { activeBotId } = useAdminSession()
  return <DashboardOverview key={activeBotId ?? "none"} botId={activeBotId} />
}

function DashboardOverview({ botId }: { botId: number | null }) {
  const { t } = useLocale()
  const { activeBot } = useAdminSession()
  const [source, setSource] = useState<Source>("all")
  const [timeRange, setTimeRange] = useState<"7" | "30" | "90">("30")
  const [pageIndex, setPageIndex] = useState(0)
  const [pageSize, setPageSize] = useState(10)

  const [overview, setOverview] = useState<OverviewResponse | null>(null)
  const [ordersPage, setOrdersPage] = useState<OrderPage | null>(null)
  const [loading, setLoading] = useState(botId !== null)
  const [ordersFetching, setOrdersFetching] = useState(false)
  const [error, setError] = useState("")

  const overviewAbortRef = useRef<AbortController | null>(null)
  const ordersAbortRef = useRef<AbortController | null>(null)

  const dateRange = useMemo(() => computeDateRange(Number(timeRange)), [timeRange])

  const loadData = useCallback(
    async (opts?: { ordersOnly?: boolean }) => {
      if (botId === null) return
      if (!opts?.ordersOnly) {
        overviewAbortRef.current?.abort()
        const controller = new AbortController()
        overviewAbortRef.current = controller
        setLoading(true)
        setError("")
        try {
          const data = await fetchStoreOverview(
            botId,
            {
              start_date: dateRange.startDate,
              end_date: dateRange.endDate,
              source,
            },
            controller.signal,
          )
          if (!controller.signal.aborted) setOverview(data)
        } catch (failure) {
          if (controller.signal.aborted) return
          if (failure instanceof AdminApiError && failure.status === 401) {
            signInAgain()
            return
          }
          setError(adminErrorText(failure, t))
        } finally {
          if (!controller.signal.aborted) setLoading(false)
        }
      }

      ordersAbortRef.current?.abort()
      const ordersController = new AbortController()
      ordersAbortRef.current = ordersController
      setOrdersFetching(true)
      try {
        const list = await fetchOrders(
          botId,
          {
            source: source !== "all" ? source : undefined,
            start_date: dateRange.startDate,
            end_date: dateRange.endDate,
            limit: pageSize,
            offset: pageIndex * pageSize,
          },
          ordersController.signal,
        )
        if (!ordersController.signal.aborted) setOrdersPage(list)
      } catch (failure) {
        if (ordersController.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) {
          signInAgain()
          return
        }
        if (!opts?.ordersOnly) {
          setError(adminErrorText(failure, t))
        }
      } finally {
        if (!ordersController.signal.aborted) setOrdersFetching(false)
      }
    },
    [botId, dateRange.startDate, dateRange.endDate, source, pageIndex, pageSize, t],
  )

  useEffect(() => {
    if (botId === null) return
    const overviewController = new AbortController()
    const ordersController = new AbortController()
    overviewAbortRef.current = overviewController
    ordersAbortRef.current = ordersController

    async function run() {
      try {
        const [data, list] = await Promise.all([
          fetchStoreOverview(
            botId!,
            {
              start_date: dateRange.startDate,
              end_date: dateRange.endDate,
              source,
            },
            overviewController.signal,
          ),
          fetchOrders(
            botId!,
            {
              source: source !== "all" ? source : undefined,
              start_date: dateRange.startDate,
              end_date: dateRange.endDate,
              limit: pageSize,
              offset: pageIndex * pageSize,
            },
            ordersController.signal,
          ),
        ])
        if (overviewController.signal.aborted || ordersController.signal.aborted) return
        setOverview(data)
        setOrdersPage(list)
        setError("")
      } catch (failure) {
        if (overviewController.signal.aborted || ordersController.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) {
          signInAgain()
          return
        }
        setError(adminErrorText(failure, t))
      } finally {
        if (!overviewController.signal.aborted) setLoading(false)
        if (!ordersController.signal.aborted) setOrdersFetching(false)
      }
    }

    void run()
    return () => {
      overviewController.abort()
      ordersController.abort()
    }
  }, [botId, dateRange.startDate, dateRange.endDate, source, pageIndex, pageSize, t])

  function handleScopeChange(next: Source) {
    setSource(next)
    setPageIndex(0)
  }

  function handleRangeChange(next: "7" | "30" | "90") {
    setTimeRange(next)
    setPageIndex(0)
  }

  const healthAlerts = overview && hasHealthAlerts(overview.health) ? overview.health : null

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

      {healthAlerts ? (
        <div className="px-4 lg:px-6">
          <Card className="border-amber-500/40 bg-amber-500/10">
            <CardContent className="flex flex-col gap-3">
              <div className="flex items-center gap-2 font-medium text-amber-900 dark:text-amber-200">
                <AlertTriangleIcon className="size-4 shrink-0" aria-hidden="true" />
                <span>{t("dashboard.healthTitle")}</span>
              </div>
              <div className="flex flex-wrap gap-2 text-xs">
                {healthAlerts.ledger_discrepancy_count > 0 ? (
                  <Badge variant="destructive">
                    {t("dashboard.healthLedger", { count: healthAlerts.ledger_discrepancy_count })}
                  </Badge>
                ) : null}
                {healthAlerts.paid_unsettled_orders_count > 0 ? (
                  <Link href={ordersPath}>
                    <Badge variant="destructive">
                      {t("dashboard.healthUnsettled", { count: healthAlerts.paid_unsettled_orders_count })}
                    </Badge>
                  </Link>
                ) : null}
                {healthAlerts.needs_reconciliation_orders_count > 0 ? (
                  <Link href={`${ordersPath}?needs_reconciliation=true`}>
                    <Badge variant="destructive">
                      {t("dashboard.healthReconcile", { count: healthAlerts.needs_reconciliation_orders_count })}
                    </Badge>
                  </Link>
                ) : null}
                {healthAlerts.pending_bank_reviews_count > 0 ? (
                  <Link href={customersPath}>
                    <Badge variant="outline" className="border-amber-600/50 bg-background">
                      {t("dashboard.healthBankReviews", { count: healthAlerts.pending_bank_reviews_count })}
                    </Badge>
                  </Link>
                ) : null}
                {healthAlerts.needs_attention_jobs_count > 0 ? (
                  <Badge variant="outline" className="border-amber-600/50 bg-background">
                    {t("dashboard.healthJobs", { count: healthAlerts.needs_attention_jobs_count })}
                  </Badge>
                ) : null}
                {healthAlerts.expired_lease_jobs_count > 0 ? (
                  <Badge variant="outline" className="border-amber-600/50 bg-background">
                    {t("dashboard.healthExpiredLeases", { count: healthAlerts.expired_lease_jobs_count })}
                  </Badge>
                ) : null}
                {healthAlerts.expired_reservations_count > 0 ? (
                  <Badge variant="outline" className="border-amber-600/50 bg-background">
                    {t("dashboard.healthExpiredRes", { count: healthAlerts.expired_reservations_count })}
                  </Badge>
                ) : null}
                {healthAlerts.missing_owner_alert_target ? (
                  <Link href={botSourcePath}>
                    <Badge variant="outline" className="border-amber-600/50 bg-background">
                      {t("dashboard.healthMissingOwner")}
                    </Badge>
                  </Link>
                ) : null}
              </div>
            </CardContent>
          </Card>
        </div>
      ) : null}

      {botId === null ? (
        <div className="px-4 lg:px-6">
          <AdminNotice>{t("bots.noActiveBotPrompt")}</AdminNotice>
        </div>
      ) : error ? (
        <div className="px-4 lg:px-6">
          <AdminNotice error>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span>{error}</span>
              <Button size="sm" variant="outline" onClick={() => void loadData()}>
                <RefreshCwIcon aria-hidden="true" />
                {t("common.tryAgain")}
              </Button>
            </div>
          </AdminNotice>
        </div>
      ) : loading || !overview ? (
        <div className="space-y-4 px-4 lg:px-6" role="status" aria-label={t("dashboard.loading")}>
          <div className="grid grid-cols-1 gap-4 @xl/main:grid-cols-2 @5xl/main:grid-cols-4">
            <Skeleton className="h-32 w-full rounded-xl" />
            <Skeleton className="h-32 w-full rounded-xl" />
            <Skeleton className="h-32 w-full rounded-xl" />
            <Skeleton className="h-32 w-full rounded-xl" />
          </div>
          <Skeleton className="h-72 w-full rounded-xl" />
          <Skeleton className="h-64 w-full rounded-xl" />
        </div>
      ) : (
        <>
          <SectionCards overview={overview} scope={source} days={Number(timeRange)} />
          <div className="px-4 lg:px-6">
            <ChartAreaInteractive
              daily={overview.daily}
              totalNetRevenueVnd={overview.net_revenue_vnd}
              scope={source}
              timeRange={timeRange}
              onTimeRangeChange={handleRangeChange}
            />
          </div>
          <DataTable
            data={ordersPage?.items ?? []}
            total={ordersPage ? ordersPage.total : null}
            pageIndex={pageIndex}
            pageSize={pageSize}
            isFetching={ordersFetching}
            scope={source}
            onScopeChange={handleScopeChange}
            onPageChange={setPageIndex}
            onPageSizeChange={(size) => {
              setPageSize(size)
              setPageIndex(0)
            }}
          />
        </>
      )}
    </div>
  )
}

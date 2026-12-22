"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import {
  AlertTriangleIcon,
  ClipboardListIcon,
  RefreshCwIcon,
  SearchIcon,
  XIcon,
} from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import { TablePagination } from "@/components/table-pagination"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  AdminApiError,
  adminErrorText,
  fetchOrders,
  formatVndString,
  type OrderPage,
  type OrderSummaryItem,
} from "@/lib/admin-api"
import { botsPath } from "@/lib/admin-navigation"
import { localeTag, type MessageKey } from "@/lib/i18n/locale"
import { usePaginatedResource } from "@/lib/use-paginated-resource"
import { cn } from "@/lib/utils"

import { OrderDetailSheet } from "./order-detail"

const STATUS_OPTIONS = [
  { value: "all", labelKey: "orders.statusAll" },
  { value: "pending", labelKey: "orders.status.pending" },
  { value: "processing", labelKey: "orders.status.processing" },
  { value: "completed", labelKey: "orders.status.completed" },
  { value: "failed", labelKey: "orders.status.failed" },
  { value: "refunded", labelKey: "orders.status.refunded" },
] as const

const SOURCE_OPTIONS = [
  { value: "all", labelKey: "source.all" },
  { value: "supplier", labelKey: "source.supplierBot" },
  { value: "own", labelKey: "source.ownStock" },
] as const

const ALLOWED_PAGE_SIZES = new Set([10, 20, 30, 50])
const SEARCH_DEBOUNCE_MS = 300

type OrderQuery = {
  status: string
  source: string
  startDate: string
  endDate: string
  search: string
  needsReconciliation: boolean
  pageIndex: number
  pageSize: number
}

function signInAgain() {
  window.location.replace("/login")
}

export function orderStatusLabelKey(status: string): MessageKey {
  if (status === "pending") return "orders.status.pending"
  if (status === "processing") return "orders.status.processing"
  if (status === "completed") return "orders.status.completed"
  if (status === "failed") return "orders.status.failed"
  if (status === "refunded") return "orders.status.refunded"
  return "orders.status.unknown"
}

export function orderStatusBadgeVariant(
  status: string,
): "default" | "secondary" | "destructive" | "outline" {
  if (status === "completed") return "secondary"
  if (status === "failed") return "destructive"
  return "outline"
}

function parseQuery(searchParams: ReturnType<typeof useSearchParams>): OrderQuery {
  const rawStatus = searchParams.get("status") ?? "all"
  const status = STATUS_OPTIONS.some((o) => o.value === rawStatus) ? rawStatus : "all"

  const rawSource = searchParams.get("source") ?? "all"
  const source = SOURCE_OPTIONS.some((o) => o.value === rawSource) ? rawSource : "all"

  const startDate = searchParams.get("start_date") ?? ""
  const endDate = searchParams.get("end_date") ?? ""
  const search = (searchParams.get("search") ?? "").trim()
  const needsReconciliation = searchParams.get("needs_reconciliation") === "true"

  const rawPage = searchParams.get("page")
  const parsedPage = rawPage && /^\d+$/.test(rawPage) ? Number(rawPage) : NaN
  const pageIndex = Number.isSafeInteger(parsedPage) && parsedPage >= 1 ? parsedPage - 1 : 0

  const rawPageSize = searchParams.get("pageSize")
  const parsedPageSize = rawPageSize && /^\d+$/.test(rawPageSize) ? Number(rawPageSize) : NaN
  const pageSize = ALLOWED_PAGE_SIZES.has(parsedPageSize) ? parsedPageSize : 20

  return { status, source, startDate, endDate, search, needsReconciliation, pageIndex, pageSize }
}

function buildSearchParams(query: OrderQuery): string {
  const params = new URLSearchParams()
  if (query.status !== "all") params.set("status", query.status)
  if (query.source !== "all") params.set("source", query.source)
  if (query.startDate) params.set("start_date", query.startDate)
  if (query.endDate) params.set("end_date", query.endDate)
  if (query.search) params.set("search", query.search)
  if (query.needsReconciliation) params.set("needs_reconciliation", "true")
  if (query.pageIndex > 0) params.set("page", String(query.pageIndex + 1))
  if (query.pageSize !== 20) params.set("pageSize", String(query.pageSize))
  return params.toString()
}

export function OrderManager() {
  const { activeBotId } = useAdminSession()
  return <OrderManagerForBot key={activeBotId ?? "none"} botId={activeBotId} />
}

function OrderManagerForBot({ botId }: { botId: number | null }) {
  const { locale, t } = useLocale()
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()

  const query = useMemo(() => parseQuery(searchParams), [searchParams])
  const queryRef = useRef(query)
  useEffect(() => {
    queryRef.current = query
  }, [query])

  const [searchInput, setSearchInput] = useState(query.search)
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null)

  useEffect(() => () => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
  }, [])

  const replaceUrlQuery = useCallback(
    (nextQuery: OrderQuery) => {
      const qs = buildSearchParams(nextQuery)
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [pathname, router],
  )

  const navigateQuery = useCallback(
    (changes: Partial<OrderQuery>) => {
      replaceUrlQuery({ ...queryRef.current, ...changes })
    },
    [replaceUrlQuery],
  )

  const buildOrderKey = useCallback(
    (q: OrderQuery) =>
      `orders:${q.status}|${q.source}|${q.startDate}|${q.endDate}|${q.search}|${q.needsReconciliation ? 1 : 0}|${q.pageIndex}|${q.pageSize}`,
    [],
  )

  const fetchOrderPage = useCallback(
    (q: OrderQuery, signal?: AbortSignal): Promise<OrderPage> => {
      if (botId === null) return Promise.reject(new Error("No active bot selected"))
      return fetchOrders(
        botId,
        {
          status: q.status !== "all" ? q.status : undefined,
          source: q.source !== "all" ? q.source : undefined,
          start_date: q.startDate || undefined,
          end_date: q.endDate || undefined,
          search: q.search || undefined,
          needs_reconciliation: q.needsReconciliation || undefined,
          limit: q.pageSize,
          offset: q.pageIndex * q.pageSize,
        },
        signal,
      )
    },
    [botId],
  )

  const getTotal = useCallback((p: OrderPage) => p.total, [])

  const {
    page,
    error,
    isInitialLoading,
    isFetching,
    prefetchPage,
    invalidateAndReload,
  } = usePaginatedResource<OrderQuery, OrderPage>({
    scopeKey: botId,
    enabled: botId !== null,
    query,
    buildKey: buildOrderKey,
    fetcher: fetchOrderPage,
    getTotal,
  })

  useEffect(() => {
    if (error instanceof AdminApiError && error.status === 401) {
      signInAgain()
    }
  }, [error])

  function handleSearchChange(value: string) {
    setSearchInput(value)
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
    searchTimerRef.current = setTimeout(() => {
      const trimmed = value.trim()
      if (trimmed !== queryRef.current.search) {
        navigateQuery({ search: trimmed, pageIndex: 0 })
      }
    }, SEARCH_DEBOUNCE_MS)
  }

  function clearSearch() {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
    setSearchInput("")
    if (query.search) navigateQuery({ search: "", pageIndex: 0 })
  }

  if (botId === null) {
    return (
      <div className="flex flex-col gap-4 px-4 py-6 lg:px-6">
        <AdminNotice>{t("bots.noActiveBotPrompt")}</AdminNotice>
        <div>
          <Link href={botsPath} className={buttonVariants({ variant: "outline" })}>
            {t("bots.goToBots")}
          </Link>
        </div>
      </div>
    )
  }

  const statusItems = STATUS_OPTIONS.map((o) => ({ value: o.value, label: t(o.labelKey) }))
  const sourceItems = SOURCE_OPTIONS.map((o) => ({ value: o.value, label: t(o.labelKey) }))

  return (
    <div className="flex flex-col gap-4 px-4 py-4 md:gap-6 md:py-6 lg:px-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
            <ClipboardListIcon className="size-5" aria-hidden="true" />
          </div>
          <div className="flex flex-col gap-0.5">
            <h1 className="font-heading text-lg font-semibold tracking-tight text-foreground">
              {t("orders.pageTitle")}
            </h1>
            <p className="text-sm text-muted-foreground">{t("orders.pageDescription")}</p>
          </div>
        </div>
        <Button
          variant="outline"
          size="sm"
          disabled={isFetching}
          onClick={() => invalidateAndReload()}
        >
          <RefreshCwIcon className={cn(isFetching && "animate-spin")} aria-hidden="true" />
          {t("common.refresh")}
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-64">
          <SearchIcon
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
          />
          <Input
            value={searchInput}
            onChange={(event) => handleSearchChange(event.target.value)}
            placeholder={t("orders.searchPlaceholder")}
            aria-label={t("orders.searchLabel")}
            className="h-8 pr-8 pl-8"
          />
          {searchInput ? (
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              aria-label={t("common.clearSearch")}
              onClick={clearSearch}
              className="absolute top-1/2 right-1 -translate-y-1/2 text-muted-foreground hover:text-foreground"
            >
              <XIcon aria-hidden="true" />
            </Button>
          ) : null}
        </div>

        <Select
          value={query.status}
          items={statusItems}
          onValueChange={(value) => {
            if (value !== null) navigateQuery({ status: value, pageIndex: 0 })
          }}
        >
          <SelectTrigger size="sm" className="w-40" aria-label={t("common.status")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {statusItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>

        <Select
          value={query.source}
          items={sourceItems}
          onValueChange={(value) => {
            if (value !== null) navigateQuery({ source: value, pageIndex: 0 })
          }}
        >
          <SelectTrigger size="sm" className="w-40" aria-label={t("dashboard.sourceFilter")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {sourceItems.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>

        <div className="flex items-center gap-1.5">
          <Label htmlFor="orders-start-date" className="sr-only">
            {t("orders.startDate")}
          </Label>
          <Input
            id="orders-start-date"
            type="date"
            value={query.startDate}
            onChange={(event) => navigateQuery({ startDate: event.target.value, pageIndex: 0 })}
            className="h-8 w-36"
          />
          <span className="text-xs text-muted-foreground">–</span>
          <Label htmlFor="orders-end-date" className="sr-only">
            {t("orders.endDate")}
          </Label>
          <Input
            id="orders-end-date"
            type="date"
            value={query.endDate}
            onChange={(event) => navigateQuery({ endDate: event.target.value, pageIndex: 0 })}
            className="h-8 w-36"
          />
        </div>

        <label className="flex cursor-pointer items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs font-medium">
          <Checkbox
            checked={query.needsReconciliation}
            onCheckedChange={(checked) =>
              navigateQuery({ needsReconciliation: Boolean(checked), pageIndex: 0 })
            }
          />
          <span>{t("orders.needsReconciliationFilter")}</span>
        </label>
      </div>

      {isInitialLoading && !error ? (
        <div className="space-y-3 rounded-lg border p-4" role="status" aria-label={t("orders.loading")}>
          <Skeleton className="h-6 w-48" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : null}

      {error && !(error instanceof AdminApiError && error.status === 401) ? (
        <AdminNotice error>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{adminErrorText(error, t)}</span>
            <Button size="sm" variant="outline" onClick={() => invalidateAndReload()}>
              {t("common.tryAgain")}
            </Button>
          </div>
        </AdminNotice>
      ) : null}

      {page !== null && !error ? (
        <div className={cn("overflow-hidden rounded-lg border transition-opacity", isFetching && "opacity-60")}>
          <Table aria-label={t("orders.tableLabel")}>
            <TableHeader>
              <TableRow>
                <TableHead>{t("orders.code")}</TableHead>
                <TableHead>{t("orders.product")}</TableHead>
                <TableHead>{t("orders.customer")}</TableHead>
                <TableHead>{t("orders.source")}</TableHead>
                <TableHead className="text-right">{t("orders.amount")}</TableHead>
                <TableHead className="text-right">{t("orders.profit")}</TableHead>
                <TableHead>{t("common.status")}</TableHead>
                <TableHead>{t("orders.createdAt")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {page.items.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={8} className="h-24 text-center text-muted-foreground">
                    {t("orders.empty")}
                  </TableCell>
                </TableRow>
              ) : (
                page.items.map((order: OrderSummaryItem) => {
                  const productName = locale === "vi" ? order.product_name_vi : order.product_name_en
                  return (
                    <TableRow key={order.id}>
                      <TableCell className="whitespace-nowrap">
                        <div className="flex flex-col items-start gap-1">
                          <Button
                            variant="link"
                            className="h-auto px-0 font-mono text-xs font-medium text-foreground"
                            onClick={() => setSelectedOrderId(order.id)}
                          >
                            {order.order_code}
                          </Button>
                          {order.needs_reconciliation ? (
                            <Badge variant="destructive" className="h-4 gap-1 px-1.5 text-[10px]">
                              <AlertTriangleIcon className="size-2.5" aria-hidden="true" />
                              {t("orders.reconcileBadge")}
                            </Badge>
                          ) : null}
                        </div>
                      </TableCell>
                      <TableCell className="max-w-52 whitespace-normal break-words">
                        <div className="font-medium">{productName}</div>
                        <div className="text-xs text-muted-foreground">
                          {t("orders.qtyValue", { qty: order.quantity })} · {order.fulfillment_mode}
                        </div>
                      </TableCell>
                      <TableCell className="font-mono text-xs">{order.telegram_user_id}</TableCell>
                      <TableCell>
                        <Badge variant="outline">
                          {t(order.source_origin === "supplier" ? "source.supplierBot" : "source.ownStock")}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right font-medium tabular-nums whitespace-nowrap">
                        {formatVndString(order.total_vnd, locale)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums whitespace-nowrap">
                        {order.profit_vnd !== null ? (
                          formatVndString(order.profit_vnd, locale)
                        ) : (
                          <Badge variant="outline" className="text-[11px] font-normal text-amber-700 dark:text-amber-400">
                            {t("orders.missingCost")}
                          </Badge>
                        )}
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-col items-start gap-1">
                          <Badge variant={orderStatusBadgeVariant(order.status)}>
                            {t(orderStatusLabelKey(order.status))}
                          </Badge>
                          <span className="text-[11px] text-muted-foreground">{order.delivery_status}</span>
                        </div>
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                        {new Date(order.created_at).toLocaleString(localeTag(locale))}
                      </TableCell>
                    </TableRow>
                  )
                })
              )}
            </TableBody>
          </Table>
        </div>
      ) : null}

      {!error ? (
        <TablePagination
          ariaLabel={t("orders.pagination")}
          pageSizeSelectId="orders-page-size"
          selectedCount={0}
          total={page ? page.total : null}
          pageIndex={query.pageIndex}
          pageSize={query.pageSize}
          pageSizes={[10, 20, 30, 50]}
          disabled={page === null}
          isFetching={isFetching}
          onPageChange={(pageIndex) => navigateQuery({ pageIndex })}
          onPageSizeChange={(pageSize) => navigateQuery({ pageSize, pageIndex: 0 })}
          onPrefetchPage={prefetchPage}
        />
      ) : null}

      {selectedOrderId !== null ? (
        <OrderDetailSheet
          key={`${botId}:${selectedOrderId}`}
          botId={botId}
          orderId={selectedOrderId}
          onClose={() => setSelectedOrderId(null)}
          onUpdated={() => invalidateAndReload()}
        />
      ) : null}
    </div>
  )
}

"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import Link from "next/link"
import { RefreshCwIcon, SearchIcon, WalletIcon, XIcon } from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import { TablePagination } from "@/components/table-pagination"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  AdminApiError,
  adminErrorText,
  fetchBankEvents,
  fetchCustomers,
  formatVndString,
  type CustomerPage,
  type CustomerSummaryItem,
} from "@/lib/admin-api"
import { botsPath } from "@/lib/admin-navigation"
import { localeTag } from "@/lib/i18n/locale"
import { usePaginatedResource } from "@/lib/use-paginated-resource"
import { cn } from "@/lib/utils"

import { BankReviewTab } from "./bank-review"
import { WalletDetailSheet } from "./wallet-detail"

const SEARCH_DEBOUNCE_MS = 300

type CustomerQuery = {
  search: string
  pageIndex: number
  pageSize: number
}

function signInAgain() {
  window.location.replace("/login")
}

export function WalletManager() {
  const { activeBotId } = useAdminSession()
  return <WalletManagerForBot key={activeBotId ?? "none"} botId={activeBotId} />
}

function WalletManagerForBot({ botId }: { botId: number | null }) {
  const { locale, t } = useLocale()
  const [activeTab, setActiveTab] = useState<"customers" | "bank-review">("customers")
  const [searchInput, setSearchInput] = useState("")
  const [committedSearch, setCommittedSearch] = useState("")
  const [pageIndex, setPageIndex] = useState(0)
  const [pageSize, setPageSize] = useState(20)
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null)
  const [pendingBankCount, setPendingBankCount] = useState<number | null>(null)

  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
  }, [])

  const loadPendingCount = useCallback(
    async (signal?: AbortSignal) => {
      if (botId === null) return
      try {
        const res = await fetchBankEvents(botId, { status: "needs_review", limit: 1, offset: 0 }, signal)
        if (!signal?.aborted) setPendingBankCount(res.total)
      } catch {
        // Non-fatal badge counter.
      }
    },
    [botId],
  )

  useEffect(() => {
    if (botId === null) return
    const controller = new AbortController()
    async function run() {
      try {
        const res = await fetchBankEvents(
          botId!,
          { status: "needs_review", limit: 1, offset: 0 },
          controller.signal,
        )
        if (!controller.signal.aborted) setPendingBankCount(res.total)
      } catch {
        // Non-fatal badge counter.
      }
    }
    void run()
    return () => controller.abort()
  }, [botId])

  const query = useMemo<CustomerQuery>(
    () => ({ search: committedSearch, pageIndex, pageSize }),
    [committedSearch, pageIndex, pageSize],
  )

  const buildKey = useCallback(
    (q: CustomerQuery) => `customers:${q.search}|${q.pageIndex}|${q.pageSize}`,
    [],
  )

  const fetcher = useCallback(
    (q: CustomerQuery, signal?: AbortSignal): Promise<CustomerPage> => {
      if (botId === null) return Promise.reject(new Error("No active bot selected"))
      return fetchCustomers(
        botId,
        {
          search: q.search || undefined,
          limit: q.pageSize,
          offset: q.pageIndex * q.pageSize,
        },
        signal,
      )
    },
    [botId],
  )

  const getTotal = useCallback((p: CustomerPage) => p.total, [])

  const {
    page,
    error,
    isInitialLoading,
    isFetching,
    prefetchPage,
    invalidateAndReload,
  } = usePaginatedResource<CustomerQuery, CustomerPage>({
    scopeKey: botId,
    enabled: botId !== null && activeTab === "customers",
    query,
    buildKey,
    fetcher,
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
      setCommittedSearch(value.trim())
      setPageIndex(0)
    }, SEARCH_DEBOUNCE_MS)
  }

  function clearSearch() {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
    setSearchInput("")
    setCommittedSearch("")
    setPageIndex(0)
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

  return (
    <div className="flex flex-col gap-4 px-4 py-4 md:gap-6 md:py-6 lg:px-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
            <WalletIcon className="size-5" aria-hidden="true" />
          </div>
          <div className="flex flex-col gap-0.5">
            <h1 className="font-heading text-lg font-semibold tracking-tight text-foreground">
              {t("customers.pageTitle")}
            </h1>
            <p className="text-sm text-muted-foreground">{t("customers.pageDescription")}</p>
          </div>
        </div>
      </div>

      <Tabs
        value={activeTab}
        onValueChange={(value) => {
          if (value === "customers" || value === "bank-review") {
            setActiveTab(value)
          }
        }}
        className="w-full flex-col gap-4"
      >
        <TabsList aria-label={t("customers.tabsLabel")}>
          <TabsTrigger value="customers">{t("customers.tabWallets")}</TabsTrigger>
          <TabsTrigger value="bank-review" className="gap-1.5">
            {t("customers.tabBankReview")}
            {pendingBankCount !== null && pendingBankCount > 0 ? (
              <Badge variant="destructive" className="h-5 min-w-5 rounded-full px-1 text-[11px] tabular-nums">
                {pendingBankCount}
              </Badge>
            ) : null}
          </TabsTrigger>
        </TabsList>

        <TabsContent value="customers" className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="relative w-full sm:w-72">
              <SearchIcon
                aria-hidden="true"
                className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
              />
              <Input
                value={searchInput}
                onChange={(event) => handleSearchChange(event.target.value)}
                placeholder={t("customers.searchPlaceholder")}
                aria-label={t("customers.searchLabel")}
                className="h-8 pr-8 pl-8"
                autoComplete="off"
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

          {isInitialLoading && !error ? (
            <div className="space-y-3 rounded-lg border p-4" role="status" aria-label={t("customers.loading")}>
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
              <Table aria-label={t("customers.tableLabel")}>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("customers.telegramUserId")}</TableHead>
                    <TableHead>{t("customers.language")}</TableHead>
                    <TableHead>{t("customers.depositCode")}</TableHead>
                    <TableHead className="text-right">{t("customers.balance")}</TableHead>
                    <TableHead>{t("customers.walletStatus")}</TableHead>
                    <TableHead>{t("customers.updatedAt")}</TableHead>
                    <TableHead className="text-right">{t("common.actions")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {page.items.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={7} className="h-24 text-center text-muted-foreground">
                        {t("customers.empty")}
                      </TableCell>
                    </TableRow>
                  ) : (
                    page.items.map((customer: CustomerSummaryItem) => (
                      <TableRow key={customer.telegram_user_id}>
                        <TableCell className="font-mono text-xs font-medium">
                          {customer.telegram_user_id}
                        </TableCell>
                        <TableCell className="uppercase text-xs text-muted-foreground">
                          {customer.language ?? "—"}
                        </TableCell>
                        <TableCell className="font-mono text-xs">
                          {customer.deposit_code ?? "—"}
                        </TableCell>
                        <TableCell className="text-right font-semibold tabular-nums whitespace-nowrap">
                          {formatVndString(customer.balance_vnd, locale)}
                        </TableCell>
                        <TableCell>
                          <Badge variant={customer.has_wallet ? "secondary" : "outline"}>
                            {customer.has_wallet
                              ? t("customers.walletActive")
                              : t("customers.walletNone")}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                          {customer.updated_at
                            ? new Date(customer.updated_at).toLocaleString(localeTag(locale))
                            : "—"}
                        </TableCell>
                        <TableCell className="text-right">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setSelectedUserId(customer.telegram_user_id)}
                          >
                            {t("customers.viewWallet")}
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </div>
          ) : null}

          {!error ? (
            <TablePagination
              ariaLabel={t("customers.pagination")}
              pageSizeSelectId="customers-page-size"
              selectedCount={0}
              total={page ? page.total : null}
              pageIndex={pageIndex}
              pageSize={pageSize}
              pageSizes={[10, 20, 30, 50]}
              disabled={page === null}
              isFetching={isFetching}
              onPageChange={setPageIndex}
              onPageSizeChange={(size) => {
                setPageSize(size)
                setPageIndex(0)
              }}
              onPrefetchPage={prefetchPage}
            />
          ) : null}
        </TabsContent>

        <TabsContent value="bank-review" className="flex flex-col gap-4">
          <BankReviewTab
            botId={botId}
            onResolved={() => {
              void loadPendingCount()
              invalidateAndReload()
            }}
          />
        </TabsContent>
      </Tabs>

      {selectedUserId !== null ? (
        <WalletDetailSheet
          key={`${botId}:${selectedUserId}`}
          botId={botId}
          userId={selectedUserId}
          onClose={() => setSelectedUserId(null)}
          onAdjusted={() => invalidateAndReload()}
        />
      ) : null}
    </div>
  )
}

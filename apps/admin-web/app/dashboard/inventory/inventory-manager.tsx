"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import Link from "next/link"
import { KeyRoundIcon, PlusIcon, RefreshCwIcon } from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import { TablePagination } from "@/components/table-pagination"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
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
  fetchInventory,
  formatVndString,
  type InventoryPage,
  type InventoryProductItem,
} from "@/lib/admin-api"
import { botsPath, productPath } from "@/lib/admin-navigation"
import { localeTag } from "@/lib/i18n/locale"
import { usePaginatedResource } from "@/lib/use-paginated-resource"
import { cn } from "@/lib/utils"

import { ImportInventorySheet } from "./import-sheet"

type InventoryQuery = {
  pageIndex: number
  pageSize: number
}

function signInAgain() {
  window.location.replace("/login")
}

export function InventoryManager() {
  const { activeBotId } = useAdminSession()
  return <InventoryManagerForBot key={activeBotId ?? "none"} botId={activeBotId} />
}

function InventoryManagerForBot({ botId }: { botId: number | null }) {
  const { locale, t } = useLocale()
  const [pageIndex, setPageIndex] = useState(0)
  const [pageSize, setPageSize] = useState(50)
  const [importTargetId, setImportTargetId] = useState<string | null | undefined>(undefined)

  const query = useMemo<InventoryQuery>(() => ({ pageIndex, pageSize }), [pageIndex, pageSize])

  const buildKey = useCallback(
    (q: InventoryQuery) => `inventory:${q.pageIndex}|${q.pageSize}`,
    [],
  )

  const fetcher = useCallback(
    (q: InventoryQuery, signal?: AbortSignal): Promise<InventoryPage> => {
      if (botId === null) return Promise.reject(new Error("No active bot selected"))
      return fetchInventory(
        botId,
        { limit: q.pageSize, offset: q.pageIndex * q.pageSize },
        signal,
      )
    },
    [botId],
  )

  const getTotal = useCallback((p: InventoryPage) => p.total, [])

  const {
    page,
    error,
    isInitialLoading,
    isFetching,
    prefetchPage,
    invalidateAndReload,
  } = usePaginatedResource<InventoryQuery, InventoryPage>({
    scopeKey: botId,
    enabled: botId !== null,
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

  const products = page?.items ?? []

  return (
    <div className="flex flex-col gap-4 px-4 py-4 md:gap-6 md:py-6 lg:px-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
            <KeyRoundIcon className="size-5" aria-hidden="true" />
          </div>
          <div className="flex flex-col gap-0.5">
            <h1 className="font-heading text-lg font-semibold tracking-tight text-foreground">
              {t("inventory.pageTitle")}
            </h1>
            <p className="text-sm text-muted-foreground">{t("inventory.pageDescription")}</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={isFetching}
            onClick={() => invalidateAndReload()}
          >
            <RefreshCwIcon className={cn(isFetching && "animate-spin")} aria-hidden="true" />
            {t("common.refresh")}
          </Button>
          <Button
            size="sm"
            disabled={products.length === 0}
            onClick={() => setImportTargetId(null)}
          >
            <PlusIcon aria-hidden="true" />
            {t("inventory.importButton")}
          </Button>
        </div>
      </div>

      {isInitialLoading && !error ? (
        <div className="space-y-3 rounded-lg border p-4" role="status" aria-label={t("inventory.loading")}>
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
        products.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed p-8 text-center">
            <p className="text-sm text-muted-foreground">{t("inventory.empty")}</p>
            <Link href={productPath} className={buttonVariants({ variant: "outline", size: "sm" })}>
              {t("inventory.goToProducts")}
            </Link>
          </div>
        ) : (
          <div className={cn("overflow-hidden rounded-lg border transition-opacity", isFetching && "opacity-60")}>
            <Table aria-label={t("inventory.tableLabel")}>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("orders.product")}</TableHead>
                  <TableHead className="text-right">{t("inventory.available")}</TableHead>
                  <TableHead className="text-right">{t("inventory.reserved")}</TableHead>
                  <TableHead className="text-right">{t("inventory.sold")}</TableHead>
                  <TableHead>{t("inventory.recentBatches")}</TableHead>
                  <TableHead className="text-right">{t("common.actions")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {products.map((item: InventoryProductItem) => {
                  const name = locale === "vi" ? item.product_name_vi : item.product_name_en
                  return (
                    <TableRow key={item.product_id}>
                      <TableCell className="whitespace-normal break-words">
                        <div className="font-medium">{name}</div>
                        <div className="font-mono text-[11px] text-muted-foreground">
                          #{item.product_id}
                        </div>
                      </TableCell>
                      <TableCell className="text-right font-semibold tabular-nums">
                        <Badge variant={item.available_count > 0 ? "secondary" : "destructive"}>
                          {item.available_count}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right tabular-nums text-muted-foreground">
                        {item.reserved_count}
                      </TableCell>
                      <TableCell className="text-right tabular-nums text-muted-foreground">
                        {item.sold_count}
                      </TableCell>
                      <TableCell className="max-w-md whitespace-normal">
                        {item.recent_batches.length === 0 ? (
                          <span className="text-xs text-muted-foreground">{t("inventory.noBatches")}</span>
                        ) : (
                          <div className="flex flex-col gap-1">
                            {item.recent_batches.slice(0, 3).map((batch) => (
                              <div
                                key={`${batch.batch_key}-${batch.created_at}`}
                                className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground"
                              >
                                <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px] text-foreground">
                                  {batch.batch_key}
                                </code>
                                <span className="tabular-nums">
                                  {t("inventory.batchCounts", {
                                    available: batch.available_count,
                                    total: batch.total_count,
                                  })}
                                </span>
                                <span className="tabular-nums">
                                  {formatVndString(batch.unit_cost_vnd, locale)}
                                </span>
                                <span>
                                  {new Date(batch.created_at).toLocaleDateString(localeTag(locale))}
                                </span>
                              </div>
                            ))}
                          </div>
                        )}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setImportTargetId(item.product_id)}
                        >
                          <PlusIcon aria-hidden="true" />
                          {t("inventory.importShort")}
                        </Button>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        )
      ) : null}

      {!error && products.length > 0 ? (
        <TablePagination
          ariaLabel={t("inventory.pagination")}
          pageSizeSelectId="inventory-page-size"
          selectedCount={0}
          total={page ? page.total : null}
          pageIndex={pageIndex}
          pageSize={pageSize}
          pageSizes={[20, 50, 100]}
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

      {importTargetId !== undefined ? (
        <ImportInventorySheet
          key={`${botId}:${importTargetId ?? "any"}`}
          botId={botId}
          products={products}
          initialProductId={importTargetId}
          onClose={() => setImportTargetId(undefined)}
          onImported={() => invalidateAndReload()}
        />
      ) : null}
    </div>
  )
}

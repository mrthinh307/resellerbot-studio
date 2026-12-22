"use client"

import Link from "next/link"
import { ArrowRightIcon, CircleCheckIcon, ClockIcon } from "lucide-react"

import { useLocale } from "@/components/locale-provider"
import { TablePagination } from "@/components/table-pagination"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { formatVndString, type OrderSummaryItem } from "@/lib/admin-api"
import { ordersPath } from "@/lib/admin-navigation"
import { sources, sourceMessageKeys, type Source } from "@/lib/dashboard-preview"
import { localeTag } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

export function DataTable({
  data,
  total,
  pageIndex,
  pageSize,
  isFetching,
  scope,
  onScopeChange,
  onPageChange,
  onPageSizeChange,
}: {
  data: OrderSummaryItem[]
  total: number | null
  pageIndex: number
  pageSize: number
  isFetching: boolean
  scope: Source
  onScopeChange: (scope: Source) => void
  onPageChange: (pageIndex: number) => void
  onPageSizeChange: (pageSize: number) => void
}) {
  const { locale, t } = useLocale()

  function changeScope(value: unknown) {
    const next = sources.find((source) => source === value)
    if (next) {
      onScopeChange(next)
    }
  }

  return (
    <Tabs value={scope} onValueChange={changeScope} className="w-full flex-col justify-start gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 lg:px-6">
        <Label htmlFor="view-selector" className="sr-only">
          {t("dashboard.sourceFilter")}
        </Label>
        <Select
          value={scope}
          onValueChange={changeScope}
          items={sources.map((value) => ({ value, label: t(sourceMessageKeys[value]) }))}
        >
          <SelectTrigger className="flex w-fit @4xl/main:hidden" size="sm" id="view-selector">
            <SelectValue placeholder={t("dashboard.sourceFilter")} />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {sources.map((value) => (
                <SelectItem key={value} value={value}>
                  {t(sourceMessageKeys[value])}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <TabsList aria-label={t("dashboard.sourceFilter")} className="hidden group-data-horizontal/tabs:h-9 @4xl/main:flex">
          {sources.map((value) => (
            <TabsTrigger key={value} value={value} className="px-3">
              {t(sourceMessageKeys[value])}
            </TabsTrigger>
          ))}
        </TabsList>

        <Button variant="outline" size="sm" nativeButton={false} render={<Link href={ordersPath} />}>
          {t("dashboard.viewAllOrders")}
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </Button>
      </div>

      <TabsContent value={scope} className="relative flex flex-col gap-4 overflow-auto px-4 lg:px-6">
        <div className={cn("overflow-hidden rounded-lg border transition-opacity", isFetching && "opacity-60")}>
          <Table aria-label={t("orders.tableLabel")}>
            <TableHeader>
              <TableRow>
                <TableHead>{t("orders.code")}</TableHead>
                <TableHead>{t("orders.product")}</TableHead>
                <TableHead>{t("orders.source")}</TableHead>
                <TableHead className="text-right">{t("orders.amount")}</TableHead>
                <TableHead>{t("orders.deliveryStatus")}</TableHead>
                <TableHead>{t("orders.createdAt")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.length > 0 ? (
                data.map((order) => (
                  <TableRow key={order.id}>
                    <TableCell className="font-mono text-xs font-medium">
                      <Link
                        href={`${ordersPath}?search=${encodeURIComponent(order.order_code)}`}
                        className="underline-offset-4 hover:underline"
                      >
                        {order.order_code}
                      </Link>
                    </TableCell>
                    <TableCell className="max-w-60 whitespace-normal break-words">
                      {locale === "vi" ? order.product_name_vi : order.product_name_en}
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline">
                        {t(order.source_origin === "supplier" ? "source.supplierBot" : "source.ownStock")}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right font-medium tabular-nums whitespace-nowrap">
                      {formatVndString(order.total_vnd, locale)}
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline">
                        {order.status === "completed" ? (
                          <CircleCheckIcon
                            aria-hidden="true"
                            data-icon="inline-start"
                            className="text-green-700 dark:text-green-400"
                          />
                        ) : (
                          <ClockIcon
                            aria-hidden="true"
                            data-icon="inline-start"
                            className="text-amber-700 dark:text-amber-400"
                          />
                        )}
                        {order.status}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                      {new Date(order.created_at).toLocaleString(localeTag(locale))}
                    </TableCell>
                  </TableRow>
                ))
              ) : (
                <TableRow>
                  <TableCell colSpan={6} className="h-24 text-center text-muted-foreground">
                    {t("orders.empty")}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
        <TablePagination
          ariaLabel={t("orders.pagination")}
          pageSizeSelectId="dashboard-rows-per-page"
          selectedCount={0}
          total={total}
          pageIndex={pageIndex}
          pageSize={pageSize}
          pageSizes={[10, 20, 30, 50]}
          disabled={total === null}
          isFetching={isFetching}
          onPageChange={onPageChange}
          onPageSizeChange={onPageSizeChange}
        />
      </TabsContent>
    </Tabs>
  )
}

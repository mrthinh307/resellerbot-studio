"use client"

import {
  ChevronLeftIcon,
  ChevronRightIcon,
  ChevronsLeftIcon,
  ChevronsRightIcon,
  Loader2Icon,
} from "lucide-react"

import { useLocale } from "@/components/locale-provider"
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

const DEFAULT_PAGE_SIZES = [10, 20, 30, 40, 50] as const

export type TablePaginationProps = {
  ariaLabel: string
  pageSizeSelectId: string
  selectedCount: number
  total: number | null
  pageIndex: number
  pageSize: number
  pageSizes?: readonly number[]
  disabled?: boolean
  isFetching?: boolean
  onPageChange: (index: number) => void
  onPageSizeChange: (size: number) => void
  onPrefetchPage?: (index: number) => void
}

export function TablePagination({
  ariaLabel,
  pageSizeSelectId,
  selectedCount,
  total,
  pageIndex,
  pageSize,
  pageSizes = DEFAULT_PAGE_SIZES,
  disabled = false,
  isFetching = false,
  onPageChange,
  onPageSizeChange,
  onPrefetchPage,
}: TablePaginationProps) {
  const { t } = useLocale()
  const pageCount = total === null ? null : Math.max(1, Math.ceil(total / pageSize))
  const canGoBack = !disabled && pageCount !== null && pageIndex > 0
  const canGoForward = !disabled && pageCount !== null && pageIndex < pageCount - 1
  const sizeItems = pageSizes.map((size) => ({ label: String(size), value: String(size) }))

  function prefetch(targetIndex: number) {
    onPrefetchPage?.(targetIndex)
  }

  return (
    <nav aria-label={ariaLabel} className="flex items-center justify-between px-4">
      <div className="hidden flex-1 text-sm text-muted-foreground lg:flex">
        {t("common.rowsSelected", { selected: selectedCount, total: total ?? "…" })}
      </div>
      <div className="flex w-full items-center gap-8 lg:w-fit">
        <div className="hidden items-center gap-2 lg:flex">
          <Label htmlFor={pageSizeSelectId} className="text-sm font-medium">
            {t("common.rowsPerPage")}
          </Label>
          <Select
            disabled={disabled}
            value={String(pageSize)}
            items={sizeItems}
            onValueChange={(value) => {
              if (value) onPageSizeChange(Number(value))
            }}
          >
            <SelectTrigger size="sm" className="w-20" id={pageSizeSelectId}>
              <SelectValue placeholder={pageSize} />
            </SelectTrigger>
            <SelectContent side="top">
              <SelectGroup>
                {sizeItems.map(({ value, label }) => (
                  <SelectItem key={value} value={value}>
                    {label}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
        </div>
        <div className="flex w-fit items-center justify-center gap-1.5 text-sm font-medium tabular-nums">
          <span>{t("common.page", { page: pageIndex + 1, pages: pageCount ?? "…" })}</span>
          {isFetching && (
            <Loader2Icon
              aria-hidden="true"
              className="size-3.5 animate-spin text-muted-foreground"
            />
          )}
        </div>
        <div className="ml-auto flex items-center gap-2 lg:ml-0">
          <Button
            variant="outline"
            className="hidden h-8 w-8 p-0 lg:flex"
            aria-label={t("common.firstPage")}
            disabled={!canGoBack}
            onClick={() => onPageChange(0)}
            onMouseEnter={() => {
              if (canGoBack) prefetch(0)
            }}
            onFocus={() => {
              if (canGoBack) prefetch(0)
            }}
          >
            <ChevronsLeftIcon aria-hidden="true" />
          </Button>
          <Button
            variant="outline"
            className="size-8"
            size="icon"
            aria-label={t("common.previousPage")}
            disabled={!canGoBack}
            onClick={() => onPageChange(pageIndex - 1)}
            onMouseEnter={() => {
              if (canGoBack) prefetch(pageIndex - 1)
            }}
            onFocus={() => {
              if (canGoBack) prefetch(pageIndex - 1)
            }}
          >
            <ChevronLeftIcon aria-hidden="true" />
          </Button>
          <Button
            variant="outline"
            className="size-8"
            size="icon"
            aria-label={t("common.nextPage")}
            disabled={!canGoForward}
            onClick={() => onPageChange(pageIndex + 1)}
            onMouseEnter={() => {
              if (canGoForward) prefetch(pageIndex + 1)
            }}
            onFocus={() => {
              if (canGoForward) prefetch(pageIndex + 1)
            }}
          >
            <ChevronRightIcon aria-hidden="true" />
          </Button>
          <Button
            variant="outline"
            className="hidden size-8 lg:flex"
            size="icon"
            aria-label={t("common.lastPage")}
            disabled={!canGoForward}
            onClick={() => {
              if (pageCount !== null) onPageChange(pageCount - 1)
            }}
            onMouseEnter={() => {
              if (canGoForward && pageCount !== null) prefetch(pageCount - 1)
            }}
            onFocus={() => {
              if (canGoForward && pageCount !== null) prefetch(pageCount - 1)
            }}
          >
            <ChevronsRightIcon aria-hidden="true" />
          </Button>
        </div>
      </div>
    </nav>
  )
}

"use client"

import { ChevronDownIcon, Columns3Icon, PlusIcon, SearchIcon, Settings2Icon, XIcon } from "lucide-react"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { AdminApiError, adminErrorText, adminRequestForBot, jsonRequest } from "@/lib/admin-api"
import { botsPath, categoryPath } from "@/lib/admin-navigation"
import { usePaginatedResource } from "@/lib/use-paginated-resource"
import { cn } from "@/lib/utils"

import { type CategoryOption, type Product, ProductForm } from "./product-form"
import { ProductTelegramSettingsSheet } from "./product-telegram-settings-sheet"
import { ProductPagination, ProductTable } from "./product-table"

const STATUS_FILTERS = [
  { value: "all", label: "products.filterAll" },
  { value: "published", label: "products.filterPublished" },
  { value: "hidden", label: "products.filterHidden" },
] as const

export type ProductStockFilter = "all" | "in_stock" | "out_of_stock"

const STOCK_FILTERS = [
  { value: "all", label: "products.stockAll" },
  { value: "in_stock", label: "products.stockInStock" },
  { value: "out_of_stock", label: "products.stockOutOfStock" },
] as const

const ALLOWED_PAGE_SIZES = new Set([10, 20, 30, 40, 50])
const SEARCH_DEBOUNCE_MS = 300

type ProductStatus = (typeof STATUS_FILTERS)[number]["value"]
type ProductCounts = Record<ProductStatus, number>
type ProductQuery = {
  status: ProductStatus
  categoryId: number | null
  stock: ProductStockFilter
  q: string
  pageIndex: number
  pageSize: number
}
type ProductPage = { items: Product[]; total: number; has_more: boolean; counts: ProductCounts }
type BulkAction = { type: "publish" | "hide" | "delete"; ids: number[] }

class OutdatedApiResponseError extends Error {}

function signInAgain() {
  window.location.replace("/login")
}

function isValidCounts(counts: unknown): counts is ProductCounts {
  if (!counts || typeof counts !== "object") return false
  const record = counts as Record<string, unknown>
  return STATUS_FILTERS.every(({ value }) => Number.isSafeInteger(record[value]))
}

function parseQuery(searchParams: ReadonlyURLSearchParams): ProductQuery {
  const rawStatus = searchParams.get("status")
  const status = STATUS_FILTERS.find((item) => item.value === rawStatus)?.value ?? "all"

  const rawCategoryId = searchParams.get("categoryId")
  const parsedCategoryId = rawCategoryId && /^\d+$/.test(rawCategoryId) ? Number(rawCategoryId) : NaN
  const categoryId = Number.isSafeInteger(parsedCategoryId) && parsedCategoryId > 0 ? parsedCategoryId : null

  const rawStock = searchParams.get("stock")
  const stock: ProductStockFilter =
    rawStock === "in_stock" || rawStock === "out_of_stock" ? rawStock : "all"

  const q = (searchParams.get("q") ?? "").trim()

  const rawPage = searchParams.get("page")
  const parsedPage = rawPage && /^\d+$/.test(rawPage) ? Number(rawPage) : NaN
  const pageIndex = Number.isSafeInteger(parsedPage) && parsedPage >= 1 ? parsedPage - 1 : 0

  const rawPageSize = searchParams.get("pageSize")
  const parsedPageSize = rawPageSize && /^\d+$/.test(rawPageSize) ? Number(rawPageSize) : NaN
  const pageSize = ALLOWED_PAGE_SIZES.has(parsedPageSize) ? parsedPageSize : 10

  return { status, categoryId, stock, q, pageIndex, pageSize }
}

function buildSearchParams(query: ProductQuery): string {
  const params = new URLSearchParams()
  if (query.status !== "all") params.set("status", query.status)
  if (query.categoryId !== null) params.set("categoryId", String(query.categoryId))
  if (query.stock !== "all") params.set("stock", query.stock)
  if (query.q !== "") params.set("q", query.q)
  if (query.pageIndex > 0) params.set("page", String(query.pageIndex + 1))
  if (query.pageSize !== 10) params.set("pageSize", String(query.pageSize))
  return params.toString()
}

type ReadonlyURLSearchParams = ReturnType<typeof useSearchParams>

function ProductVisibilityDialog({
  botId,
  product,
  onClose,
  onSaved,
}: {
  botId: number
  product: Product
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useLocale()
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)
  const hide = product.is_visible
  const action = hide ? t("common.hide") : t("common.publish")

  async function confirm() {
    if (submitting.current) return
    submitting.current = true
    setSaving(true)
    setError("")
    try {
      await adminRequestForBot(botId, `/products/${product.id}/visibility`, jsonRequest("PUT", { is_visible: !hide }))
      toast.success(t(hide ? "products.hiddenToast" : "products.publishedToast"))
      onSaved()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
      else setError(adminErrorText(failure, t))
    } finally {
      submitting.current = false
      setSaving(false)
    }
  }

  return (
    <AlertDialog open onOpenChange={(open) => { if (!open && !submitting.current) onClose() }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t(hide ? "products.hideTitle" : "products.publishTitle", { name: product.name_en })}</AlertDialogTitle>
          <AlertDialogDescription>
            {hide
              ? t("products.hideVisibleDescription")
              : product.category_is_visible
                ? t("products.publishVisibleDescription")
                : t("products.publishHiddenCategoryDescription")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error && <AdminNotice error>{error}</AdminNotice>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={saving}>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction disabled={saving} onClick={confirm}>
            {saving ? t("common.saving") : action}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function ProductDeleteDialog({
  botId,
  product,
  onClose,
  onDeleted,
}: {
  botId: number
  product: Product
  onClose: () => void
  onDeleted: () => void
}) {
  const { t } = useLocale()
  const [error, setError] = useState("")
  const [deleting, setDeleting] = useState(false)
  const submitting = useRef(false)

  async function confirm() {
    if (submitting.current) return
    submitting.current = true
    setDeleting(true)
    setError("")
    try {
      await adminRequestForBot(botId, `/products/${product.id}`, { method: "DELETE" })
      toast.success(t("products.deletedToast"))
      onDeleted()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
      else setError(adminErrorText(failure, t))
    } finally {
      submitting.current = false
      setDeleting(false)
    }
  }

  return (
    <AlertDialog open onOpenChange={(open) => { if (!open && !submitting.current) onClose() }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t("products.deleteTitle", { name: product.name_en })}</AlertDialogTitle>
          <AlertDialogDescription>
            {t("products.deleteDescription")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error && <AdminNotice error>{error}</AdminNotice>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={deleting}>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction variant="destructive" disabled={deleting} onClick={confirm}>
            {deleting ? t("products.bulkDeleting") : t("common.delete")}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function BulkProductActionDialog({
  action,
  botId,
  onClose,
  onCompleted,
}: {
  action: BulkAction
  botId: number
  onClose: () => void
  onCompleted: () => void
}) {
  const { t } = useLocale()
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)
  const count = action.ids.length
  const noun = t(count === 1 ? "products.singular" : "products.plural")

  const copy = {
    publish: {
      title: t("products.bulkPublishTitle", { count, noun }),
      description: t("products.bulkPublishDescription"),
      button: t("products.bulkPublishButton"),
      busy: t("products.bulkPublishing"),
      toast: t("products.bulkPublishedToast", { count, noun }),
      variant: "default" as const,
    },
    hide: {
      title: t("products.bulkHideTitle", { count, noun }),
      description: t("products.bulkHideDescription"),
      button: t("products.bulkHideButton"),
      busy: t("products.bulkHiding"),
      toast: t("products.bulkHiddenToast", { count, noun }),
      variant: "default" as const,
    },
    delete: {
      title: t("products.bulkDeleteTitle", { count, noun }),
      description: t("products.bulkDeleteDescription"),
      button: t("products.bulkDeleteButton"),
      busy: t("products.bulkDeleting"),
      toast: t("products.bulkDeletedToast", { count, noun }),
      variant: "destructive" as const,
    },
  }[action.type]

  async function confirm() {
    if (submitting.current) return
    submitting.current = true
    setSaving(true)
    setError("")
    try {
      if (action.type === "delete") {
        await adminRequestForBot(botId, "/products/bulk-delete", jsonRequest("POST", { product_ids: action.ids }))
      } else {
        await adminRequestForBot(
          botId,
          "/products/visibility",
          jsonRequest("PUT", { product_ids: action.ids, is_visible: action.type === "publish" })
        )
      }
      toast.success(copy.toast)
      onCompleted()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
      else setError(adminErrorText(failure, t))
    } finally {
      submitting.current = false
      setSaving(false)
    }
  }

  return (
    <AlertDialog open onOpenChange={(open) => { if (!open && !submitting.current) onClose() }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{copy.title}</AlertDialogTitle>
          <AlertDialogDescription>{copy.description}</AlertDialogDescription>
        </AlertDialogHeader>
        {error && <AdminNotice error>{error}</AdminNotice>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={saving}>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction variant={copy.variant} disabled={saving} onClick={confirm}>
            {saving ? copy.busy : copy.button}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export function ProductManager() {
  const { activeBotId } = useAdminSession()
  return <ProductManagerForBot key={activeBotId ?? "none"} activeBotId={activeBotId} />
}

function ProductManagerForBot({ activeBotId }: { activeBotId: number | null }) {
  const { t } = useLocale()
  const { refreshSession } = useAdminSession()
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()

  const query = useMemo(() => parseQuery(searchParams), [searchParams])
  const queryRef = useRef(query)
  useEffect(() => {
    queryRef.current = query
  }, [query])

  const [searchInput, setSearchInput] = useState(query.q)
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
  }, [])

  const [categoryOptions, setCategoryOptions] = useState<CategoryOption[] | null>(null)
  const [productSettingsOpen, setProductSettingsOpen] = useState(false)
  const [categoryTick, setCategoryTick] = useState(0)
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [reordering, setReordering] = useState(false)

  const [showVietnamese, setShowVietnamese] = useState(true)
  const [showCategory, setShowCategory] = useState(true)
  const [showFulfillment, setShowFulfillment] = useState(true)
  const [showPrice, setShowPrice] = useState(true)
  const [showStatus, setShowStatus] = useState(true)
  const [showDisplayOrder, setShowDisplayOrder] = useState(true)

  const [editor, setEditor] = useState<Product | "new" | null>(null)
  const [visibility, setVisibility] = useState<Product | null>(null)
  const [deleting, setDeleting] = useState<Product | null>(null)
  const [bulkAction, setBulkAction] = useState<BulkAction | null>(null)
  const [needsCategoryNotice, setNeedsCategoryNotice] = useState(false)

  const replaceUrlQuery = useCallback(
    (nextQuery: ProductQuery) => {
      const qs = buildSearchParams(nextQuery)
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [pathname, router]
  )

  const buildProductKey = useCallback(
    (q: ProductQuery) =>
      `products:${q.status}|${q.categoryId ?? "all"}|${q.stock}|${q.q}|${q.pageIndex}|${q.pageSize}`,
    []
  )
  const fetchProducts = useCallback(
    async (q: ProductQuery, signal?: AbortSignal): Promise<ProductPage> => {
      if (activeBotId === null) {
        throw new Error("No active bot selected.")
      }
      const params = new URLSearchParams({
        status: q.status,
        offset: String(q.pageIndex * q.pageSize),
        limit: String(q.pageSize),
      })
      if (q.categoryId !== null) params.set("category_id", String(q.categoryId))
      if (q.stock !== "all") params.set("stock", q.stock)
      if (q.q !== "") params.set("q", q.q)

      const nextPage = await adminRequestForBot<ProductPage>(activeBotId, `/products?${params}`, {
        signal,
      })
      if (!Number.isSafeInteger(nextPage.total) || !isValidCounts(nextPage.counts)) {
        throw new OutdatedApiResponseError()
      }
      return nextPage
    },
    [activeBotId]
  )
  const getProductTotal = useCallback((p: ProductPage) => p.total, [])

  const {
    page,
    error,
    isInitialLoading,
    isFetching,
    invalidationCount,
    prefetchPage,
    setPageOptimistic,
    invalidateAndReload,
  } = usePaginatedResource<ProductQuery, ProductPage>({
    scopeKey: activeBotId,
    enabled: activeBotId !== null,
    query,
    buildKey: buildProductKey,
    fetcher: fetchProducts,
    getTotal: getProductTotal,
  })

  const counts = page?.counts ?? null

  const activeSelectedIds = useMemo(() => {
    if (!page) return []
    const visibleIds = new Set(page.items.map((item) => item.id))
    return selectedIds.filter((id) => visibleIds.has(id))
  }, [page, selectedIds])

  const errorMessageKey = useMemo(() => {
    if (!error) return null
    if (error instanceof AdminApiError && error.status === 401) return null
    if (error instanceof OutdatedApiResponseError) return "products.outdatedApi" as const
    return "api.loadProductsFailed" as const
  }, [error])

  useEffect(() => {
    if (error instanceof AdminApiError && error.status === 401) {
      signInAgain()
    }
  }, [error])

  useEffect(() => {
    if (!page) return
    const lastPageIndex = Math.max(0, Math.ceil(page.total / query.pageSize) - 1)
    if (query.pageIndex > lastPageIndex) {
      replaceUrlQuery({ ...query, pageIndex: lastPageIndex })
    }
  }, [page, query, replaceUrlQuery])

  useEffect(() => {
    if (activeBotId === null) return
    const controller = new AbortController()
    async function loadCategories() {
      try {
        const options = await adminRequestForBot<CategoryOption[]>(activeBotId, "/categories/options", {
          signal: controller.signal,
        })
        if (controller.signal.aborted) return
        setCategoryOptions(options)
        if (options.length > 0) setNeedsCategoryNotice(false)
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
        else setCategoryOptions([])
      }
    }
    void loadCategories()
    return () => controller.abort()
  }, [activeBotId, categoryTick, invalidationCount])

  function navigateQuery(changes: Partial<ProductQuery>, options?: { invalidate?: boolean }) {
    setSelectedIds([])
    if (options?.invalidate) {
      invalidateAndReload()
      setCategoryTick((tick) => tick + 1)
    }
    const nextQuery = { ...queryRef.current, ...changes }
    const currentQs = buildSearchParams(queryRef.current)
    const nextQs = buildSearchParams(nextQuery)
    if (currentQs !== nextQs) {
      replaceUrlQuery(nextQuery)
    } else if (!options?.invalidate) {
      invalidateAndReload()
    }
  }

  function reloadCurrentPage() {
    setSelectedIds([])
    invalidateAndReload()
    setCategoryTick((tick) => tick + 1)
  }

  function selectStatus(value: string | null) {
    const filter = STATUS_FILTERS.find(({ value: status }) => status === value)
    if (filter && filter.value !== query.status) {
      navigateQuery({ status: filter.value, pageIndex: 0 })
    }
  }

  function selectCategory(value: string | null) {
    if (value === null) return
    const nextCategoryId = value === "all" ? null : Number(value)
    if (nextCategoryId !== query.categoryId) {
      navigateQuery({ categoryId: nextCategoryId, pageIndex: 0 })
    }
  }

  function selectStock(value: string | null) {
    const filter = STOCK_FILTERS.find(({ value: stock }) => stock === value)
    if (filter && filter.value !== query.stock) {
      navigateQuery({ stock: filter.value, pageIndex: 0 })
    }
  }

  function handleSearchChange(nextValue: string) {
    setSearchInput(nextValue)
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
    searchTimerRef.current = setTimeout(() => {
      const trimmed = nextValue.trim()
      if (trimmed !== queryRef.current.q) {
        navigateQuery({ q: trimmed, pageIndex: 0 })
      }
    }, SEARCH_DEBOUNCE_MS)
  }

  function clearSearch() {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current)
    setSearchInput("")
    if (query.q !== "") {
      navigateQuery({ q: "", pageIndex: 0 })
    }
  }

  function handleAddProduct() {
    if (categoryOptions !== null && categoryOptions.length === 0) {
      setNeedsCategoryNotice(true)
      toast.info(t("products.createCategoryFirst"), {
        action: {
          label: t("products.goToCategories"),
          onClick: () => router.push(categoryPath),
        },
      })
      return
    }
    setEditor("new")
  }

  function toggleSelect(id: number, selected: boolean) {
    setSelectedIds((current) => {
      if (selected) return current.includes(id) ? current : [...current, id]
      return current.filter((existing) => existing !== id)
    })
  }

  function toggleSelectAll(selected: boolean) {
    if (!page) return
    setSelectedIds(selected ? page.items.map((item) => item.id) : [])
  }

  async function handleReorder(reordered: Product[]) {
    if (!page || reordering) return
    const previousPage = page
    setPageOptimistic((current) => ({ ...current, items: reordered }))
    setReordering(true)
    try {
      await adminRequestForBot(
        activeBotId,
        "/products/order",
        jsonRequest("PUT", { product_ids: reordered.map((product) => product.id) })
      )
      toast.success(t("products.displayOrderUpdated"))
      invalidateAndReload()
    } catch (failure) {
      setPageOptimistic(() => previousPage)
      if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
      else toast.error(adminErrorText(failure, t))
    } finally {
      setReordering(false)
    }
  }

  async function handleOrderChange(product: Product, newOrder: number): Promise<boolean> {
    try {
      await adminRequestForBot(
        activeBotId,
        `/products/${product.id}/order`,
        jsonRequest("PUT", { sort_order: newOrder })
      )
      toast.success(t("products.displayOrderUpdated"))
      invalidateAndReload()
      return true
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
      else toast.error(adminErrorText(failure, t))
      return false
    }
  }

  const statusItems = STATUS_FILTERS.map(({ value, label }) => ({
    value,
    label: counts ? `${t(label)} (${counts[value]})` : t(label),
  }))

  const stockFilterItems = STOCK_FILTERS.map(({ value, label }) => ({
    value,
    label: t(label),
  }))

  const categoryFilterItems = [
    { value: "all", label: t("common.allCategories") },
    ...(categoryOptions ?? []).map((option) => ({
      value: String(option.id),
      label: option.is_visible ? option.name_en : `${option.name_en} (${t("products.categoryHidden")})`,
    })),
  ]
  if (
    query.categoryId !== null &&
    !(categoryOptions ?? []).some((option) => option.id === query.categoryId)
  ) {
    categoryFilterItems.push({
      value: String(query.categoryId),
      label: categoryOptions === null ? t("products.loadingCategory") : t("products.categoryNumber", { id: query.categoryId }),
    })
  }

  const hasNoCategories = categoryOptions !== null && categoryOptions.length === 0

  if (activeBotId === null) {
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
    <div className="flex flex-col gap-4 py-4 md:gap-6 md:py-6">
      <Tabs
        value={query.status}
        onValueChange={selectStatus}
        className="w-full flex-col justify-start gap-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 lg:px-6">
          <div className="flex items-center gap-2">
            <Label htmlFor="product-status-selector" className="sr-only">
              {t("common.status")}
            </Label>
            <Select value={query.status} items={statusItems} onValueChange={selectStatus}>
              <SelectTrigger className="flex w-fit @4xl/main:hidden" size="sm" id="product-status-selector">
                <SelectValue placeholder={t("common.status")} />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {statusItems.map(({ value, label }) => (
                    <SelectItem key={value} value={value}>{label}</SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
            <TabsList
              aria-label={t("products.statusFilter")}
              className="hidden group-data-horizontal/tabs:h-9 @4xl/main:flex"
            >
              {STATUS_FILTERS.map(({ value, label }) => (
                <TabsTrigger key={value} value={value} className="px-2">
                  {t(label)}
                  {counts !== null && (
                    <Badge variant="secondary" className="h-5 min-w-5 rounded-full bg-muted-foreground/30 px-1 tabular-nums">
                      {counts[value]}
                    </Badge>
                  )}
                </TabsTrigger>
              ))}
            </TabsList>
          </div>
          <div className="flex w-full flex-wrap items-center justify-end gap-2 sm:w-auto">
            <div className="relative w-full sm:w-52 md:w-56">
              <SearchIcon
                aria-hidden="true"
                className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
              />
              <Input
                value={searchInput}
                onChange={(event) => handleSearchChange(event.target.value)}
                placeholder={t("products.searchPlaceholder")}
                aria-label={t("products.searchLabel")}
                className="h-8 pr-8 pl-8"
              />
              {searchInput && (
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
              )}
            </div>
            <div className="w-full sm:w-44">
              <Label htmlFor="product-category-filter" className="sr-only">
                {t("products.category")}
              </Label>
              <Select
                value={query.categoryId === null ? "all" : String(query.categoryId)}
                items={categoryFilterItems}
                disabled={categoryOptions === null}
                onValueChange={selectCategory}
              >
                <SelectTrigger size="sm" id="product-category-filter" className="w-full">
                  <SelectValue placeholder={t("common.allCategories")} />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {categoryFilterItems.map((item) => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
            <div className="w-full sm:w-40">
              <Label htmlFor="product-stock-filter" className="sr-only">
                {t("products.stockFilter")}
              </Label>
              <Select
                value={query.stock}
                items={stockFilterItems}
                onValueChange={selectStock}
              >
                <SelectTrigger size="sm" id="product-stock-filter" className="w-full">
                  <SelectValue placeholder={t("products.stockAll")} />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {stockFilterItems.map((item) => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <Button
                type="button"
                variant="outline"
                aria-label={t("products.telegramSettings")}
                title={t("products.telegramSettings")}
                onClick={() => setProductSettingsOpen(true)}
              >
                <Settings2Icon aria-hidden="true" />
                <span className="hidden lg:inline">{t("products.telegramSettings")}</span>
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger render={<Button variant="outline" className="gap-2" />}>
                  <Columns3Icon data-icon="inline-start" aria-hidden="true" />
                  <span className="hidden lg:inline">{t("common.customizeColumns")}</span>
                  <span className="lg:hidden">{t("common.columns")}</span>
                  <ChevronDownIcon data-icon="inline-end" aria-hidden="true" />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-56">
                  <DropdownMenuCheckboxItem checked={showVietnamese} onCheckedChange={setShowVietnamese}>
                    {t("products.vietnamese")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showCategory} onCheckedChange={setShowCategory}>
                    {t("products.category")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showFulfillment} onCheckedChange={setShowFulfillment}>
                    {t("products.fulfillmentColumn")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showPrice} onCheckedChange={setShowPrice}>
                    {t("products.price")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showStatus} onCheckedChange={setShowStatus}>
                    {t("common.status")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showDisplayOrder} onCheckedChange={setShowDisplayOrder}>
                    {t("products.displayOrder")}
                  </DropdownMenuCheckboxItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <Button
                variant="outline"
                disabled={categoryOptions === null}
                onClick={handleAddProduct}
              >
                <PlusIcon aria-hidden="true" />
                <span className="sr-only lg:not-sr-only">{t("products.add")}</span>
              </Button>
            </div>
          </div>
        </div>

        <TabsContent value={query.status} className="relative flex flex-col gap-4 overflow-auto px-4 lg:px-6">
          {needsCategoryNotice && hasNoCategories && (
            <AdminNotice>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>{t("products.createCategoryFirst")}</span>
                <Link href={categoryPath} className={buttonVariants({ variant: "outline", size: "sm" })}>
                  {t("products.goToCategories")}
                </Link>
              </div>
            </AdminNotice>
          )}
          {page !== null && activeSelectedIds.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-muted/40 px-3 py-2">
              <span className="text-sm font-medium">
                {t("products.selected", {
                  count: activeSelectedIds.length,
                  noun: t(activeSelectedIds.length === 1 ? "products.singular" : "products.plural"),
                })}
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setBulkAction({ type: "publish", ids: activeSelectedIds })}
                >
                  {t("common.publish")}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setBulkAction({ type: "hide", ids: activeSelectedIds })}
                >
                  {t("common.hide")}
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => setBulkAction({ type: "delete", ids: activeSelectedIds })}
                >
                  {t("common.delete")}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label={t("common.clear")}
                  title={t("common.clear")}
                  onClick={() => setSelectedIds([])}
                >
                  <XIcon aria-hidden="true" />
                </Button>
              </div>
            </div>
          )}
          {isInitialLoading && errorMessageKey === null && (
            <div className="space-y-3 rounded-lg border p-4" role="status" aria-label={t("products.loading")}>
              <Skeleton className="h-5 w-48" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          )}
          {errorMessageKey !== null && (
            <AdminNotice error>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>{t(errorMessageKey)}</span>
                <Button variant="outline" size="sm" onClick={reloadCurrentPage}>
                  {t("common.tryAgain")}
                </Button>
              </div>
            </AdminNotice>
          )}
          {page !== null && errorMessageKey === null && (
            hasNoCategories && page.items.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-3 rounded-lg border p-8 text-center">
                <p className="text-sm text-muted-foreground">
                  {t("products.noCategoriesYet")}
                </p>
                <Link href={categoryPath} className={buttonVariants({ variant: "outline", size: "sm" })}>
                  {t("products.createCategory")}
                </Link>
              </div>
            ) : (
              <div className={cn("transition-opacity duration-150", isFetching && "opacity-60")}>
                <ProductTable
                  products={page.items}
                  selectedIds={activeSelectedIds}
                  reordering={reordering}
                  showVietnamese={showVietnamese}
                  showCategory={showCategory}
                  showFulfillment={showFulfillment}
                  showPrice={showPrice}
                  showStatus={showStatus}
                  showDisplayOrder={showDisplayOrder}
                  onToggleSelect={toggleSelect}
                  onToggleSelectAll={toggleSelectAll}
                  onReorder={handleReorder}
                  onEdit={setEditor}
                  onOrderChange={handleOrderChange}
                  onVisibilityChange={setVisibility}
                  onDelete={setDeleting}
                />
              </div>
            )
          )}
          {errorMessageKey === null && !(hasNoCategories && page !== null && page.items.length === 0) && (
            <ProductPagination
              disabled={page === null}
              isFetching={isFetching}
              selectedCount={activeSelectedIds.length}
              total={page ? page.total : null}
              pageIndex={query.pageIndex}
              pageSize={query.pageSize}
              onPageChange={(pageIndex) => navigateQuery({ pageIndex })}
              onPageSizeChange={(pageSize) => navigateQuery({ pageSize, pageIndex: 0 })}
              onPrefetchPage={prefetchPage}
            />
          )}
        </TabsContent>
      </Tabs>

      {productSettingsOpen && activeBotId !== null && (
        <ProductTelegramSettingsSheet
          botId={activeBotId}
          onOpenChange={setProductSettingsOpen}
        />
      )}
      {editor && categoryOptions && (
        <ProductForm
          botId={activeBotId}
          product={editor === "new" ? null : editor}
          categoryOptions={categoryOptions}
          defaultCategoryId={query.categoryId}
          onUnauthorized={signInAgain}
          onClose={() => setEditor(null)}
          onSaved={() => {
            const isNew = editor === "new"
            setEditor(null)
            if (isNew) {
              navigateQuery({ status: "hidden", pageIndex: 0 }, { invalidate: true })
            } else {
              reloadCurrentPage()
            }
            void refreshSession()
          }}
        />
      )}
      {visibility && (
        <ProductVisibilityDialog
          botId={activeBotId}
          product={visibility}
          onClose={() => setVisibility(null)}
          onSaved={() => {
            setVisibility(null)
            reloadCurrentPage()
            void refreshSession()
          }}
        />
      )}
      {deleting && (
        <ProductDeleteDialog
          botId={activeBotId}
          product={deleting}
          onClose={() => setDeleting(null)}
          onDeleted={() => {
            setDeleting(null)
            reloadCurrentPage()
            void refreshSession()
          }}
        />
      )}
      {bulkAction && (
        <BulkProductActionDialog
          action={bulkAction}
          botId={activeBotId}
          onClose={() => setBulkAction(null)}
          onCompleted={() => {
            setBulkAction(null)
            reloadCurrentPage()
            void refreshSession()
          }}
        />
      )}
    </div>
  )
}

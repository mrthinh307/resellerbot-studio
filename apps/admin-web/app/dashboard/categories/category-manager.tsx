"use client"

import { ChevronDownIcon, Columns3Icon, PlusIcon, SearchIcon, Settings2Icon, XIcon } from "lucide-react"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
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
import { useLocale } from "@/components/locale-provider"
import { AdminApiError, adminErrorText, adminRequestForBot, jsonRequest } from "@/lib/admin-api"
import { botsPath, productPath } from "@/lib/admin-navigation"
import { usePaginatedResource } from "@/lib/use-paginated-resource"
import { cn } from "@/lib/utils"

import { CategoryGridSettingsSheet } from "./category-grid-settings-sheet"
import { type Category, CategoryForm } from "./category-form"
import { CategoryPagination, CategoryTable } from "./category-table"

const STATUS_FILTERS = [
  { value: "all", label: "categories.filterAll" },
  { value: "published", label: "categories.filterPublished" },
  { value: "hidden", label: "categories.filterHidden" },
] as const
const PAGE_SIZES = [10, 20, 30, 40, 50] as const

type CategoryStatus = (typeof STATUS_FILTERS)[number]["value"]
type CategoryCounts = Record<CategoryStatus, number>
type CategoryQuery = {
  status: CategoryStatus
  q: string
  pageIndex: number
  pageSize: number
}
type CategoryPage = { items: Category[]; total: number; counts: CategoryCounts }
type BulkAction = { type: "publish" | "hide" | "delete"; ids: number[] }

class OutdatedApiResponseError extends Error {}

function parseCategoryQuery(searchParams: URLSearchParams): CategoryQuery {
  const rawStatus = searchParams.get("status")
  const status: CategoryStatus =
    rawStatus === "published" || rawStatus === "hidden" ? rawStatus : "all"

  const q = (searchParams.get("q") ?? "").trim()

  const rawPage = Number(searchParams.get("page"))
  const pageIndex = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0

  const rawPageSize = Number(searchParams.get("pageSize"))
  const pageSize = PAGE_SIZES.includes(rawPageSize as (typeof PAGE_SIZES)[number])
    ? rawPageSize
    : 10

  return { status, q, pageIndex, pageSize }
}

function buildCategoryUrl(pathname: string, query: CategoryQuery): string {
  const params = new URLSearchParams()
  if (query.status !== "all") params.set("status", query.status)
  if (query.q) params.set("q", query.q)
  if (query.pageIndex > 0) params.set("page", String(query.pageIndex + 1))
  if (query.pageSize !== 10) params.set("pageSize", String(query.pageSize))
  const qs = params.toString()
  return qs ? `${pathname}?${qs}` : pathname
}

function signInAgain() {
  window.location.replace("/login")
}

function isValidCounts(counts: unknown): counts is CategoryCounts {
  if (!counts || typeof counts !== "object") return false
  const record = counts as Record<string, unknown>
  return STATUS_FILTERS.every(({ value }) => Number.isSafeInteger(record[value]))
}

function CategoryVisibilityDialog({ botId, category, onClose, onSaved }: {
  botId: number
  category: Category
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useLocale()
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)
  const hide = category.is_visible
  const title = t(hide ? "categories.hideTitle" : "categories.publishTitle", { name: category.name_en })
  const action = hide ? t("common.hide") : t("common.publish")

  async function confirm() {
    if (submitting.current) return
    submitting.current = true
    setSaving(true)
    setError("")
    try {
      await adminRequestForBot(botId, `/categories/${category.id}/visibility`, jsonRequest("PUT", { is_visible: !hide }))
      toast.success(t(hide ? "categories.hiddenToast" : "categories.publishedToast"))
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
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>
            {t(hide ? "categories.hideDescription" : "categories.publishDescription")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error && <AdminNotice error>{error}</AdminNotice>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={saving}>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction disabled={saving} onClick={confirm}>{saving ? t("common.saving") : action}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function CategoryDeleteDialog({ botId, category, onClose, onDeleted }: {
  botId: number
  category: Category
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
      await adminRequestForBot(botId, `/categories/${category.id}`, { method: "DELETE" })
      toast.success(t("categories.deletedToast"))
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
          <AlertDialogTitle>{t("categories.deleteTitle", { name: category.name_en })}</AlertDialogTitle>
          <AlertDialogDescription>
            {t("categories.deleteDescription")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {category.product_count > 0 && (
          <AdminNotice>
            {t("categories.containsProducts", {
              count: category.product_count,
              noun: t(category.product_count === 1 ? "categories.productSingular" : "categories.productPlural"),
            })}{" "}
            <Link
              href={`${productPath}?categoryId=${category.id}`}
              className="font-medium underline underline-offset-4"
              onClick={onClose}
            >
              {t("categories.viewProducts")}
            </Link>
          </AdminNotice>
        )}
        {error && <AdminNotice error>{error}</AdminNotice>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={deleting}>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction variant="destructive" disabled={deleting} onClick={confirm}>
            {deleting ? t("categories.bulkDeleting") : t("common.delete")}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function BulkCategoryActionDialog({
  action,
  botId,
  affectedProductCount = 0,
  onClose,
  onCompleted,
}: {
  action: BulkAction
  botId: number
  affectedProductCount?: number
  onClose: () => void
  onCompleted: () => void
}) {
  const { t } = useLocale()
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)
  const count = action.ids.length
  const noun = t(count === 1 ? "categories.singular" : "categories.plural")

  const copy = {
    publish: {
      title: t("categories.bulkPublishTitle", { count, noun }),
      description: t("categories.bulkPublishDescription"),
      button: t("categories.bulkPublishButton"),
      busy: t("categories.bulkPublishing"),
      toast: t("categories.bulkPublishedToast", { count, noun }),
      variant: "default" as const,
    },
    hide: {
      title: t("categories.bulkHideTitle", { count, noun }),
      description: t("categories.bulkHideDescription"),
      button: t("categories.bulkHideButton"),
      busy: t("categories.bulkHiding"),
      toast: t("categories.bulkHiddenToast", { count, noun }),
      variant: "default" as const,
    },
    delete: {
      title: t("categories.bulkDeleteTitle", { count, noun }),
      description: t("categories.bulkDeleteDescription"),
      button: t("categories.bulkDeleteButton"),
      busy: t("categories.bulkDeleting"),
      toast: t("categories.bulkDeletedToast", { count, noun }),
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
        await adminRequestForBot(botId, "/categories/bulk-delete", jsonRequest("POST", { category_ids: action.ids }))
      } else {
        await adminRequestForBot(
          botId,
          "/categories/visibility",
          jsonRequest("PUT", { category_ids: action.ids, is_visible: action.type === "publish" })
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
        {action.type === "delete" && affectedProductCount > 0 && (
          <AdminNotice error>
            {t("categories.bulkContainsProducts", {
              count: affectedProductCount,
              noun: t(affectedProductCount === 1 ? "categories.productSingular" : "categories.productPlural"),
            })}
          </AdminNotice>
        )}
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

export function CategoryManager() {
  const { activeBotId } = useAdminSession()
  return <CategoryManagerForBot key={activeBotId ?? "none"} activeBotId={activeBotId} />
}

function CategoryManagerForBot({ activeBotId }: { activeBotId: number | null }) {
  const { t } = useLocale()
  const { refreshSession } = useAdminSession()
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const searchParamsKey = searchParams.toString()
  const query = useMemo(
    () => parseCategoryQuery(new URLSearchParams(searchParamsKey)),
    [searchParamsKey]
  )

  const [searchDraft, setSearchDraft] = useState(query.q)
  const [syncedQ, setSyncedQ] = useState(query.q)
  const [pendingQ, setPendingQ] = useState<string | null>(null)

  if (query.q !== syncedQ) {
    setSyncedQ(query.q)
    if (pendingQ === query.q) {
      setPendingQ(null)
    } else {
      setPendingQ(null)
      setSearchDraft(query.q)
    }
  }

  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [reordering, setReordering] = useState(false)
  const [showVietnamese, setShowVietnamese] = useState(true)
  const [showProducts, setShowProducts] = useState(true)
  const [showStatus, setShowStatus] = useState(true)
  const [showDisplayOrder, setShowDisplayOrder] = useState(true)
  const [editor, setEditor] = useState<Category | "new" | null>(null)
  const [gridSettingsOpen, setGridSettingsOpen] = useState(false)
  const [visibility, setVisibility] = useState<Category | null>(null)
  const [deleting, setDeleting] = useState<Category | null>(null)
  const [bulkAction, setBulkAction] = useState<BulkAction | null>(null)

  const buildCategoryKey = useCallback(
    (q: CategoryQuery) => `categories:${q.status}|${q.q}|${q.pageIndex}|${q.pageSize}`,
    []
  )
  const fetchCategories = useCallback(
    async (q: CategoryQuery, signal?: AbortSignal): Promise<CategoryPage> => {
      if (activeBotId === null) {
        throw new Error("No active bot selected.")
      }
      const params = new URLSearchParams({
        status: q.status,
        offset: String(q.pageIndex * q.pageSize),
        limit: String(q.pageSize),
      })
      if (q.q) {
        params.set("q", q.q)
      }
      const nextPage = await adminRequestForBot<CategoryPage>(activeBotId, `/categories?${params}`, { signal })
      if (
        !Number.isSafeInteger(nextPage.total) ||
        !isValidCounts(nextPage.counts) ||
        (nextPage.items.length > 0 &&
          !nextPage.items.every((item) => Number.isSafeInteger(item.product_count)))
      ) {
        throw new OutdatedApiResponseError()
      }
      return nextPage
    },
    [activeBotId]
  )
  const getCategoryTotal = useCallback((p: CategoryPage) => p.total, [])

  const {
    page,
    error,
    isInitialLoading,
    isFetching,
    prefetchPage,
    setPageOptimistic,
    invalidateAndReload,
  } = usePaginatedResource<CategoryQuery, CategoryPage>({
    scopeKey: activeBotId,
    enabled: activeBotId !== null,
    query,
    buildKey: buildCategoryKey,
    fetcher: fetchCategories,
    getTotal: getCategoryTotal,
  })

  const counts = page?.counts ?? null

  const activeSelectedIds = useMemo(() => {
    if (!page) return []
    const visibleIds = new Set(page.items.map((item) => item.id))
    return selectedIds.filter((id) => visibleIds.has(id))
  }, [page, selectedIds])

  const selectedAffectedProductCount = useMemo(() => {
    if (!bulkAction || bulkAction.type !== "delete" || !page) return 0
    const selectedSet = new Set(bulkAction.ids)
    return page.items
      .filter((item) => selectedSet.has(item.id))
      .reduce((sum, item) => sum + item.product_count, 0)
  }, [bulkAction, page])

  const errorMessageKey = useMemo(() => {
    if (!error) return null
    if (error instanceof AdminApiError && error.status === 401) return null
    if (error instanceof OutdatedApiResponseError) return "categories.outdatedApi" as const
    return "api.loadCategoriesFailed" as const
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
      const clampedUrl = buildCategoryUrl(pathname, { ...query, pageIndex: lastPageIndex })
      router.replace(clampedUrl, { scroll: false })
    }
  }, [page, query, pathname, router])

  useEffect(() => {
    const trimmed = searchDraft.trim()
    if (trimmed === query.q) return
    const timer = window.setTimeout(() => {
      setPendingQ(trimmed)
      setSelectedIds([])
      const nextUrl = buildCategoryUrl(pathname, { ...query, q: trimmed, pageIndex: 0 })
      router.replace(nextUrl, { scroll: false })
    }, 250)
    return () => window.clearTimeout(timer)
  }, [searchDraft, query, pathname, router])

  function loadPage(changes: Partial<CategoryQuery> = {}, options?: { invalidate?: boolean }) {
    setSelectedIds([])
    if (options?.invalidate) {
      invalidateAndReload()
    }
    const currentUrl = searchParamsKey ? `${pathname}?${searchParamsKey}` : pathname
    const nextUrl = buildCategoryUrl(pathname, { ...query, ...changes })
    if (nextUrl !== currentUrl) {
      router.replace(nextUrl, { scroll: false })
    } else if (!options?.invalidate) {
      invalidateAndReload()
    }
  }

  function clearSearch() {
    setSearchDraft("")
    if (query.q !== "") {
      setPendingQ("")
      loadPage({ q: "", pageIndex: 0 })
    }
  }

  function selectStatus(value: string | null) {
    const filter = STATUS_FILTERS.find(({ value: status }) => status === value)
    if (filter && filter.value !== query.status) loadPage({ status: filter.value, pageIndex: 0 })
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

  async function handleReorder(reordered: Category[]) {
    if (!page || reordering) return
    const previousPage = page
    setPageOptimistic((current) => ({ ...current, items: reordered }))
    setReordering(true)
    try {
      await adminRequestForBot(
        activeBotId,
        "/categories/order",
        jsonRequest("PUT", { category_ids: reordered.map((category) => category.id) })
      )
      toast.success(t("categories.displayOrderUpdated"))
      invalidateAndReload()
    } catch (failure) {
      setPageOptimistic(() => previousPage)
      if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
      else toast.error(adminErrorText(failure, t))
    } finally {
      setReordering(false)
    }
  }

  async function handleInlineOrderChange(category: Category, sortOrder: number) {
    try {
      await adminRequestForBot(
        activeBotId,
        `/categories/${category.id}/order`,
        jsonRequest("PUT", { sort_order: sortOrder })
      )
      toast.success(t("categories.displayOrderUpdated"))
      invalidateAndReload()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
      } else {
        toast.error(adminErrorText(failure, t))
      }
      throw failure
    }
  }

  const statusItems = STATUS_FILTERS.map(({ value, label }) => ({
    value,
    label: counts ? `${t(label)} (${counts[value]})` : t(label),
  }))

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
            <Label htmlFor="category-status-selector" className="sr-only">
              {t("common.status")}
            </Label>
            <Select value={query.status} items={statusItems} onValueChange={selectStatus}>
              <SelectTrigger className="flex w-fit @4xl/main:hidden" size="sm" id="category-status-selector">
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
              aria-label={t("categories.statusFilter")}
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
          <div className="flex w-full flex-wrap items-center justify-end gap-2 sm:w-auto sm:flex-nowrap">
            <div className="relative min-w-0 flex-1 sm:w-56 sm:flex-initial md:w-64">
              <SearchIcon
                className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                value={searchDraft}
                onChange={(event) => setSearchDraft(event.target.value)}
                placeholder={t("categories.searchPlaceholder")}
                aria-label={t("categories.searchLabel")}
                className="h-8 pr-7 pl-8"
              />
              {searchDraft && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  aria-label={t("common.clearSearch")}
                  className="absolute top-1/2 right-1 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                  onClick={clearSearch}
                >
                  <XIcon aria-hidden="true" />
                </Button>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <Button
                type="button"
                variant="outline"
                aria-label={t("categories.telegramLayout")}
                title={t("categories.telegramLayout")}
                onClick={() => setGridSettingsOpen(true)}
              >
                <Settings2Icon aria-hidden="true" />
                <span className="hidden lg:inline">{t("categories.telegramLayout")}</span>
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
                    {t("categories.vietnamese")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showProducts} onCheckedChange={setShowProducts}>
                    {t("categories.products")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showStatus} onCheckedChange={setShowStatus}>
                    {t("common.status")}
                  </DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem checked={showDisplayOrder} onCheckedChange={setShowDisplayOrder}>
                    {t("categories.displayOrder")}
                  </DropdownMenuCheckboxItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <Button variant="outline" onClick={() => setEditor("new")}>
                <PlusIcon aria-hidden="true" />
                <span className="sr-only lg:not-sr-only">{t("categories.add")}</span>
              </Button>
            </div>
          </div>
        </div>
        <TabsContent value={query.status} className="relative flex flex-col gap-4 overflow-auto px-4 lg:px-6">
          {page !== null && activeSelectedIds.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-muted/40 px-3 py-2">
              <span className="text-sm font-medium">
                {t("categories.selected", {
                  count: activeSelectedIds.length,
                  noun: t(activeSelectedIds.length === 1 ? "categories.singular" : "categories.plural"),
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
            <div className="space-y-3 rounded-lg border p-4" role="status" aria-label={t("categories.loading")}>
              <Skeleton className="h-5 w-48" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          )}
          {errorMessageKey !== null && (
            <AdminNotice error>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>{t(errorMessageKey)}</span>
                <Button variant="outline" size="sm" onClick={() => invalidateAndReload()}>{t("common.tryAgain")}</Button>
              </div>
            </AdminNotice>
          )}
          {page !== null && errorMessageKey === null && (
            <div className={cn("transition-opacity duration-150", isFetching && "opacity-60")}>
              <CategoryTable
                categories={page.items}
                selectedIds={activeSelectedIds}
                reordering={reordering}
                showVietnamese={showVietnamese}
                showProducts={showProducts}
                showStatus={showStatus}
                showDisplayOrder={showDisplayOrder}
                onToggleSelect={toggleSelect}
                onToggleSelectAll={toggleSelectAll}
                onReorder={handleReorder}
                onOrderChange={handleInlineOrderChange}
                onEdit={setEditor}
                onVisibilityChange={setVisibility}
                onDelete={setDeleting}
              />
            </div>
          )}
          {errorMessageKey === null && (
            <CategoryPagination
              disabled={page === null}
              isFetching={isFetching}
              selectedCount={activeSelectedIds.length}
              total={page ? page.total : null}
              pageIndex={query.pageIndex}
              pageSize={query.pageSize}
              onPageChange={(pageIndex) => loadPage({ pageIndex })}
              onPageSizeChange={(pageSize) => loadPage({ pageSize, pageIndex: 0 })}
              onPrefetchPage={prefetchPage}
            />
          )}
        </TabsContent>
      </Tabs>

      {editor && activeBotId !== null && <CategoryForm
        botId={activeBotId}
        category={editor === "new" ? null : editor}
        onUnauthorized={signInAgain}
        onClose={() => setEditor(null)}
        onSaved={() => {
          const isNew = editor === "new"
          setEditor(null)
          loadPage(isNew ? { status: "hidden", pageIndex: 0 } : {}, { invalidate: true })
          void refreshSession()
        }}
      />}
      {visibility && activeBotId !== null && <CategoryVisibilityDialog
        botId={activeBotId}
        category={visibility}
        onClose={() => setVisibility(null)}
        onSaved={() => { setVisibility(null); loadPage({}, { invalidate: true }); void refreshSession() }}
      />}
      {deleting && activeBotId !== null && <CategoryDeleteDialog
        botId={activeBotId}
        category={deleting}
        onClose={() => setDeleting(null)}
        onDeleted={() => { setDeleting(null); loadPage({}, { invalidate: true }); void refreshSession() }}
      />}
      {bulkAction && activeBotId !== null && <BulkCategoryActionDialog
        action={bulkAction}
        botId={activeBotId}
        affectedProductCount={selectedAffectedProductCount}
        onClose={() => setBulkAction(null)}
        onCompleted={() => { setBulkAction(null); loadPage({}, { invalidate: true }); void refreshSession() }}
      />}
      {gridSettingsOpen && activeBotId !== null && (
        <CategoryGridSettingsSheet
          botId={activeBotId}
          onOpenChange={setGridSettingsOpen}
        />
      )}
    </div>
  )
}

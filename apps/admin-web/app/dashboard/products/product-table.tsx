"use client"

import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
  type UniqueIdentifier,
} from "@dnd-kit/core"
import { restrictToVerticalAxis } from "@dnd-kit/modifiers"
import {
  arrayMove,
  SortableContext,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import {
  CircleCheckIcon,
  CircleDashedIcon,
  EllipsisVerticalIcon,
  GripVerticalIcon,
} from "lucide-react"
import { type KeyboardEvent, useId, useMemo, useRef, useState } from "react"

import { useCurrency } from "@/components/currency-provider"
import { useLocale } from "@/components/locale-provider"
import { TablePagination } from "@/components/table-pagination"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"

import type { Product } from "./product-form"

const MAX_SORT_ORDER = 2147483647

type ProductTableProps = {
  products: Product[]
  selectedIds: number[]
  reordering: boolean
  showVietnamese: boolean
  showCategory: boolean
  showFulfillment?: boolean
  showPrice: boolean
  showStatus: boolean
  showDisplayOrder: boolean
  emptyMessage?: string
  onToggleSelect: (id: number, selected: boolean) => void
  onToggleSelectAll: (selected: boolean) => void
  onReorder: (products: Product[]) => void
  onEdit: (product: Product) => void
  onOrderChange: (product: Product, newOrder: number) => Promise<boolean> | boolean | void
  onVisibilityChange: (product: Product) => void
  onDelete: (product: Product) => void
}

function DragHandle({ id, disabled }: { id: number; disabled: boolean }) {
  const { t } = useLocale()
  const { attributes, listeners } = useSortable({ id, disabled })
  return (
    <Button
      {...attributes}
      {...listeners}
      disabled={disabled}
      variant="ghost"
      size="icon"
      className="size-7 cursor-grab text-muted-foreground hover:bg-transparent active:cursor-grabbing"
    >
      <GripVerticalIcon className="size-3 text-muted-foreground" aria-hidden="true" />
      <span className="sr-only">{t("common.dragToReorder")}</span>
    </Button>
  )
}

function DisplayOrderInput({
  product,
  disabled,
  onOrderChange,
}: {
  product: Product
  disabled: boolean
  onOrderChange: (product: Product, newOrder: number) => Promise<boolean> | boolean | void
}) {
  const { t } = useLocale()
  const [draft, setDraft] = useState(String(product.sort_order))
  const [syncedOrder, setSyncedOrder] = useState(product.sort_order)
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const revertedRef = useRef(false)

  if (product.sort_order !== syncedOrder) {
    setSyncedOrder(product.sort_order)
    setDraft(String(product.sort_order))
  }

  async function commit() {
    if (savingRef.current) return
    const trimmed = draft.trim()
    const parsed = /^\d+$/.test(trimmed) ? Number(trimmed) : NaN
    if (!Number.isSafeInteger(parsed) || parsed < 0 || parsed > MAX_SORT_ORDER) {
      setDraft(String(product.sort_order))
      return
    }
    if (parsed === product.sort_order) {
      setDraft(String(product.sort_order))
      return
    }
    savingRef.current = true
    setSaving(true)
    try {
      const ok = await onOrderChange(product, parsed)
      if (ok === false) {
        setDraft(String(product.sort_order))
      }
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      event.preventDefault()
      revertedRef.current = true
      setDraft(String(product.sort_order))
      event.currentTarget.blur()
      return
    }
    if (event.key === "Enter") {
      event.preventDefault()
      void commit()
      event.currentTarget.blur()
    }
  }

  function handleBlur() {
    if (revertedRef.current) {
      revertedRef.current = false
      return
    }
    void commit()
  }

  return (
    <div className="flex justify-end">
      <Label htmlFor={`${product.id}-sort-order`} className="sr-only">
        {t("products.displayOrderFor", { name: product.name_en })}
      </Label>
      <Input
        id={`${product.id}-sort-order`}
        type="number"
        min={0}
        max={MAX_SORT_ORDER}
        step={1}
        disabled={disabled || saving}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={handleKeyDown}
        onBlur={handleBlur}
        className="h-8 w-16 [appearance:textfield] border-transparent bg-transparent text-right tabular-nums shadow-none hover:bg-input/30 focus-visible:border focus-visible:bg-background dark:bg-transparent dark:hover:bg-input/30 dark:focus-visible:bg-input/30 [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
      />
    </div>
  )
}

function DraggableProductRow({
  product,
  isSelected,
  dragDisabled,
  reordering,
  showVietnamese,
  showCategory,
  showFulfillment = true,
  showPrice,
  showStatus,
  showDisplayOrder,
  onToggleSelect,
  onEdit,
  onOrderChange,
  onVisibilityChange,
  onDelete,
}: {
  product: Product
  isSelected: boolean
  dragDisabled: boolean
  reordering: boolean
  showVietnamese: boolean
  showCategory: boolean
  showFulfillment?: boolean
  showPrice: boolean
  showStatus: boolean
  showDisplayOrder: boolean
  onToggleSelect: (id: number, selected: boolean) => void
  onEdit: (product: Product) => void
  onOrderChange: (product: Product, newOrder: number) => Promise<boolean> | boolean | void
  onVisibilityChange: (product: Product) => void
  onDelete: (product: Product) => void
}) {
  const { t } = useLocale()
  const { formatPrice } = useCurrency()
  const { transform, transition, setNodeRef, isDragging } = useSortable({
    id: product.id,
    disabled: dragDisabled,
  })

  return (
    <TableRow
      data-state={isSelected ? "selected" : undefined}
      data-dragging={isDragging}
      ref={setNodeRef}
      className="relative z-0 data-[dragging=true]:z-10 data-[dragging=true]:opacity-80"
      style={{
        transform: CSS.Transform.toString(transform),
        transition,
      }}
    >
      <TableCell className="w-8">
        <DragHandle id={product.id} disabled={dragDisabled} />
      </TableCell>
      <TableCell className="w-8">
        <div className="flex items-center justify-center">
          <Checkbox
            checked={isSelected}
            onCheckedChange={(checked) => onToggleSelect(product.id, !!checked)}
            aria-label={t("products.selectItem", { name: product.name_en })}
          />
        </div>
      </TableCell>
      <TableCell className="font-medium whitespace-normal break-words">
        <div className="flex flex-col items-start gap-1">
          <Button
            variant="link"
            className="h-auto w-fit px-0 text-left font-medium whitespace-normal break-words text-foreground"
            onClick={() => onEdit(product)}
          >
            {product.name_en}
          </Button>
          {(product.source_id != null ||
            product.source_name ||
            (product.stock_quantity !== null && product.stock_quantity !== undefined)) && (
            <div className="flex flex-wrap items-center gap-1.5">
              {product.source_name && (
                <Badge variant="secondary" className="h-4 px-1.5 text-[11px] font-normal">
                  {product.source_name}
                </Badge>
              )}
              {product.stock_quantity !== null && product.stock_quantity !== undefined && (
                <Badge
                  variant={product.stock_quantity === 0 ? "destructive" : "outline"}
                  className="h-4 px-1.5 text-[11px] font-normal tabular-nums"
                >
                  {product.stock_quantity === 0
                    ? t("products.outOfStock")
                    : t("products.inStock", { count: product.stock_quantity })}
                </Badge>
              )}
            </div>
          )}
        </div>
      </TableCell>
      {showVietnamese && (
        <TableCell className="text-muted-foreground whitespace-normal break-words" lang="vi">
          {product.name_vi}
        </TableCell>
      )}
      {showCategory && (
        <TableCell>
          <Badge variant="outline" className="px-1.5 text-muted-foreground">
            <span>{product.category_name_en}</span>
            {!product.category_is_visible && (
              <span className="text-muted-foreground/70">({t("products.categoryHidden")})</span>
            )}
          </Badge>
        </TableCell>
      )}
      {showFulfillment && (
        <TableCell>
          {(() => {
            const mode = product.fulfillment_mode ?? (product.source_id != null ? "supplier" : "unconfigured")
            if (mode === "supplier") {
              return <Badge variant="secondary">{t("products.fulfillment.supplier")}</Badge>
            }
            if (mode === "inventory") {
              return <Badge variant="outline">{t("products.fulfillment.inventory")}</Badge>
            }
            if (mode === "manual") {
              return <Badge variant="outline">{t("products.fulfillment.manual")}</Badge>
            }
            return (
              <Badge
                variant="outline"
                className="border-amber-500/50 bg-amber-500/10 text-amber-800 dark:text-amber-300"
              >
                {t("products.fulfillment.unconfigured")}
              </Badge>
            )
          })()}
        </TableCell>
      )}
      {showPrice && (
        <TableCell className="text-right tabular-nums whitespace-nowrap">
          <div className="flex flex-col items-end gap-0.5">
            <div className="flex items-center justify-end gap-1.5">
              {product.pricing_mode === "markup" && (
                <Badge variant="secondary" className="h-4 px-1.5 text-[10px] font-medium">
                  {t("products.autoMarkupBadge")}
                </Badge>
              )}
              <span>{formatPrice(product.price_vnd)}</span>
            </div>
            {product.source_price_vnd !== null && product.source_price_vnd !== undefined && (
              <span className="text-[11px] text-muted-foreground">
                {t("products.sourceCost", { cost: formatPrice(product.source_price_vnd) })}
              </span>
            )}
          </div>
        </TableCell>
      )}
      {showStatus && (
        <TableCell>
          <Badge variant="outline" className="px-1.5 text-muted-foreground">
            {product.is_visible ? (
              <CircleCheckIcon aria-hidden="true" className="fill-green-500 dark:fill-green-400" />
            ) : (
              <CircleDashedIcon aria-hidden="true" />
            )}
            {product.is_visible ? t("common.published") : t("common.hidden")}
          </Badge>
        </TableCell>
      )}
      {showDisplayOrder && (
        <TableCell>
          <DisplayOrderInput
            key={`${product.id}-${product.sort_order}`}
            product={product}
            disabled={reordering}
            onOrderChange={onOrderChange}
          />
        </TableCell>
      )}
      <TableCell className="w-12 pr-2 sm:w-16 sm:pr-4">
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <Button
                variant="ghost"
                className="ml-auto flex size-8 text-muted-foreground data-open:bg-muted"
                size="icon"
              />
            }
          >
            <EllipsisVerticalIcon aria-hidden="true" />
            <span className="sr-only">{t("products.actionLabel", { name: product.name_en })}</span>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-32">
            <DropdownMenuItem onClick={() => onEdit(product)}>{t("common.edit")}</DropdownMenuItem>
            <DropdownMenuItem onClick={() => onVisibilityChange(product)}>
              {product.is_visible ? t("common.hide") : t("common.publish")}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem variant="destructive" onClick={() => onDelete(product)}>
              {t("common.delete")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </TableCell>
    </TableRow>
  )
}

export function ProductTable({
  products,
  selectedIds,
  reordering,
  showVietnamese,
  showCategory,
  showFulfillment = true,
  showPrice,
  showStatus,
  showDisplayOrder,
  emptyMessage,
  onToggleSelect,
  onToggleSelectAll,
  onReorder,
  onEdit,
  onOrderChange,
  onVisibilityChange,
  onDelete,
}: ProductTableProps) {
  const { t } = useLocale()
  const sortableId = useId()
  const sensors = useSensors(
    useSensor(MouseSensor, {}),
    useSensor(TouchSensor, {}),
    useSensor(KeyboardSensor, {})
  )
  const productIds = useMemo<UniqueIdentifier[]>(
    () => products.map(({ id }) => id),
    [products]
  )
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds])
  const selectedOnPageCount = products.filter((product) => selectedSet.has(product.id)).length
  const allSelected = products.length > 0 && selectedOnPageCount === products.length
  const someSelected = selectedOnPageCount > 0 && !allSelected
  const dragDisabled = reordering || products.length <= 1
  const columnCount =
    4 +
    Number(showVietnamese) +
    Number(showCategory) +
    Number(showFulfillment) +
    Number(showPrice) +
    Number(showStatus) +
    Number(showDisplayOrder)

  function handleDragEnd(event: DragEndEvent) {
    const { active, over } = event
    if (!dragDisabled && active && over && active.id !== over.id) {
      const oldIndex = productIds.indexOf(active.id)
      const newIndex = productIds.indexOf(over.id)
      if (oldIndex !== -1 && newIndex !== -1) {
        onReorder(arrayMove(products, oldIndex, newIndex))
      }
    }
  }

  return (
    <div className="overflow-hidden rounded-lg border">
      <DndContext
        collisionDetection={closestCenter}
        modifiers={[restrictToVerticalAxis]}
        onDragEnd={handleDragEnd}
        sensors={sensors}
        id={sortableId}
      >
        <Table aria-label={t("products.tableLabel")}>
          <TableHeader>
            <TableRow>
              <TableHead className="w-8" />
              <TableHead className="w-8">
                <div className="flex items-center justify-center">
                  <Checkbox
                    checked={allSelected}
                    indeterminate={someSelected}
                    disabled={products.length === 0}
                    onCheckedChange={(checked) => onToggleSelectAll(!!checked)}
                    aria-label={t("products.selectAllOnPage")}
                  />
                </div>
              </TableHead>
              <TableHead>{t("products.name")}</TableHead>
              {showVietnamese && <TableHead>{t("products.vietnamese")}</TableHead>}
              {showCategory && <TableHead className="w-px sm:w-44">{t("products.category")}</TableHead>}
              {showFulfillment && <TableHead className="w-px sm:w-32">{t("products.fulfillmentColumn")}</TableHead>}
              {showPrice && (
                <TableHead className="w-px sm:w-32">
                  <div className="w-full text-right">{t("products.price")}</div>
                </TableHead>
              )}
              {showStatus && <TableHead className="w-px sm:w-36">{t("common.status")}</TableHead>}
              {showDisplayOrder && (
                <TableHead className="w-px sm:w-32">
                  <div className="w-full text-right">{t("products.displayOrder")}</div>
                </TableHead>
              )}
              <TableHead className="w-12 pr-2 sm:w-16 sm:pr-4">
                <span className="sr-only">{t("common.actions")}</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody className="**:data-[slot=table-cell]:first:w-8">
            {products.length === 0 ? (
              <TableRow>
                <TableCell colSpan={columnCount} className="h-24 text-center text-muted-foreground">
                  {emptyMessage ?? t("products.noResults")}
                </TableCell>
              </TableRow>
            ) : (
              <SortableContext items={productIds} strategy={verticalListSortingStrategy}>
                {products.map((product) => (
                  <DraggableProductRow
                    key={product.id}
                    product={product}
                    isSelected={selectedSet.has(product.id)}
                    dragDisabled={dragDisabled}
                    reordering={reordering}
                    showVietnamese={showVietnamese}
                    showCategory={showCategory}
                    showFulfillment={showFulfillment}
                    showPrice={showPrice}
                    showStatus={showStatus}
                    showDisplayOrder={showDisplayOrder}
                    onToggleSelect={onToggleSelect}
                    onEdit={onEdit}
                    onOrderChange={onOrderChange}
                    onVisibilityChange={onVisibilityChange}
                    onDelete={onDelete}
                  />
                ))}
              </SortableContext>
            )}
          </TableBody>
        </Table>
      </DndContext>
    </div>
  )
}

type ProductPaginationProps = {
  disabled?: boolean
  isFetching?: boolean
  selectedCount: number
  total: number | null
  pageIndex: number
  pageSize: number
  onPageChange: (index: number) => void
  onPageSizeChange: (size: number) => void
  onPrefetchPage?: (index: number) => void
}

export function ProductPagination(props: ProductPaginationProps) {
  const { t } = useLocale()
  return (
    <TablePagination
      {...props}
      ariaLabel={t("products.pagination")}
      pageSizeSelectId="product-page-size"
    />
  )
}

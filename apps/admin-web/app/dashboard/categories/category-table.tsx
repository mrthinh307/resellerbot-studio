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
import Link from "next/link"
import { useId, useMemo, useRef, useState } from "react"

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
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { productPath } from "@/lib/admin-navigation"

import type { Category } from "./category-form"

type CategoryTableProps = {
  categories: Category[]
  selectedIds: number[]
  reordering: boolean
  showVietnamese: boolean
  showProducts: boolean
  showStatus: boolean
  showDisplayOrder: boolean
  onToggleSelect: (id: number, selected: boolean) => void
  onToggleSelectAll: (selected: boolean) => void
  onReorder: (categories: Category[]) => void
  onOrderChange: (category: Category, sortOrder: number) => Promise<void> | void
  onEdit: (category: Category) => void
  onVisibilityChange: (category: Category) => void
  onDelete: (category: Category) => void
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

function InlineOrderInput({
  category,
  disabled = false,
  onOrderChange,
}: {
  category: Category
  disabled?: boolean
  onOrderChange: (category: Category, sortOrder: number) => Promise<void> | void
}) {
  const { t } = useLocale()
  const [draft, setDraft] = useState(() => String(category.sort_order))
  const [syncedOrder, setSyncedOrder] = useState(category.sort_order)
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const skipNextBlurRef = useRef(false)

  if (category.sort_order !== syncedOrder) {
    setSyncedOrder(category.sort_order)
    setDraft(String(category.sort_order))
  }

  async function commit(valueToCommit: string) {
    if (savingRef.current) return
    const trimmed = valueToCommit.trim()
    if (!/^\d+$/.test(trimmed)) {
      setDraft(String(category.sort_order))
      return
    }
    const parsed = Number(trimmed)
    if (!Number.isSafeInteger(parsed) || parsed < 0 || parsed > 2147483647) {
      setDraft(String(category.sort_order))
      return
    }
    if (parsed === category.sort_order) {
      setDraft(String(category.sort_order))
      return
    }
    savingRef.current = true
    setSaving(true)
    try {
      await onOrderChange(category, parsed)
    } catch {
      setDraft(String(category.sort_order))
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }

  return (
    <form
      className="flex justify-end"
      onSubmit={(event) => {
        event.preventDefault()
        void commit(draft)
      }}
    >
      <Input
        type="number"
        min={0}
        max={2147483647}
        step={1}
        disabled={disabled || saving}
        value={draft}
        aria-label={t("categories.displayOrderFor", { name: category.name_en })}
        className="h-8 w-16 border-transparent bg-transparent text-right tabular-nums shadow-none hover:bg-input/30 focus-visible:border focus-visible:bg-background dark:bg-transparent dark:hover:bg-input/30 dark:focus-visible:bg-input/30"
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => {
          if (skipNextBlurRef.current) {
            skipNextBlurRef.current = false
            return
          }
          void commit(draft)
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault()
            skipNextBlurRef.current = true
            setDraft(String(category.sort_order))
            event.currentTarget.blur()
          }
        }}
      />
    </form>
  )
}

function DraggableCategoryRow({
  category,
  isSelected,
  dragDisabled,
  reordering,
  showVietnamese,
  showProducts,
  showStatus,
  showDisplayOrder,
  onToggleSelect,
  onOrderChange,
  onEdit,
  onVisibilityChange,
  onDelete,
}: {
  category: Category
  isSelected: boolean
  dragDisabled: boolean
  reordering: boolean
  showVietnamese: boolean
  showProducts: boolean
  showStatus: boolean
  showDisplayOrder: boolean
  onToggleSelect: (id: number, selected: boolean) => void
  onOrderChange: (category: Category, sortOrder: number) => Promise<void> | void
  onEdit: (category: Category) => void
  onVisibilityChange: (category: Category) => void
  onDelete: (category: Category) => void
}) {
  const { t } = useLocale()
  const { transform, transition, setNodeRef, isDragging } = useSortable({
    id: category.id,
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
        <DragHandle id={category.id} disabled={dragDisabled} />
      </TableCell>
      <TableCell className="w-8">
        <div className="flex items-center justify-center">
          <Checkbox
            checked={isSelected}
            onCheckedChange={(checked) => onToggleSelect(category.id, !!checked)}
            aria-label={t("categories.selectItem", { name: category.name_en })}
          />
        </div>
      </TableCell>
      <TableCell className="font-medium whitespace-normal break-words">
        <Button
          variant="link"
          className="h-auto w-fit px-0 text-left font-medium whitespace-normal break-words text-foreground"
          onClick={() => onEdit(category)}
        >
          {category.name_en}
        </Button>
      </TableCell>
      {showVietnamese && (
        <TableCell className="text-muted-foreground whitespace-normal break-words" lang="vi">
          {category.name_vi}
        </TableCell>
      )}
      {showProducts && (
        <TableCell>
          <Badge
            variant="secondary"
            className="tabular-nums"
            render={<Link href={`${productPath}?categoryId=${category.id}`} />}
          >
            {t("categories.productCount", {
              count: category.product_count,
              noun: t(category.product_count === 1 ? "categories.productSingular" : "categories.productPlural"),
            })}
          </Badge>
        </TableCell>
      )}
      {showStatus && (
        <TableCell>
          <Badge variant="outline" className="px-1.5 text-muted-foreground">
            {category.is_visible ? (
              <CircleCheckIcon aria-hidden="true" className="fill-green-500 dark:fill-green-400" />
            ) : (
              <CircleDashedIcon aria-hidden="true" />
            )}
            {category.is_visible ? t("common.published") : t("common.hidden")}
          </Badge>
        </TableCell>
      )}
      {showDisplayOrder && (
        <TableCell className="text-right tabular-nums">
          <InlineOrderInput
            category={category}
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
            <span className="sr-only">{t("categories.actionLabel", { name: category.name_en })}</span>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-36">
            <DropdownMenuItem onClick={() => onEdit(category)}>{t("common.edit")}</DropdownMenuItem>
            <DropdownMenuItem render={<Link href={`${productPath}?categoryId=${category.id}`} />}>
              {t("categories.viewProducts")}
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => onVisibilityChange(category)}>
              {category.is_visible ? t("common.hide") : t("common.publish")}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem variant="destructive" onClick={() => onDelete(category)}>
              {t("common.delete")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </TableCell>
    </TableRow>
  )
}

export function CategoryTable({
  categories,
  selectedIds,
  reordering,
  showVietnamese,
  showProducts,
  showStatus,
  showDisplayOrder,
  onToggleSelect,
  onToggleSelectAll,
  onReorder,
  onOrderChange,
  onEdit,
  onVisibilityChange,
  onDelete,
}: CategoryTableProps) {
  const { t } = useLocale()
  const sortableId = useId()
  const sensors = useSensors(
    useSensor(MouseSensor, {}),
    useSensor(TouchSensor, {}),
    useSensor(KeyboardSensor, {})
  )
  const categoryIds = useMemo<UniqueIdentifier[]>(
    () => categories.map(({ id }) => id),
    [categories]
  )
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds])
  const selectedOnPageCount = categories.filter((category) => selectedSet.has(category.id)).length
  const allSelected = categories.length > 0 && selectedOnPageCount === categories.length
  const someSelected = selectedOnPageCount > 0 && !allSelected
  const dragDisabled = reordering || categories.length <= 1
  const columnCount =
    4 +
    Number(showVietnamese) +
    Number(showProducts) +
    Number(showStatus) +
    Number(showDisplayOrder)

  function handleDragEnd(event: DragEndEvent) {
    const { active, over } = event
    if (!dragDisabled && active && over && active.id !== over.id) {
      const oldIndex = categoryIds.indexOf(active.id)
      const newIndex = categoryIds.indexOf(over.id)
      if (oldIndex !== -1 && newIndex !== -1) {
        onReorder(arrayMove(categories, oldIndex, newIndex))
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
        <Table aria-label={t("categories.tableLabel")}>
          <TableHeader>
            <TableRow>
              <TableHead className="w-8" />
              <TableHead className="w-8">
                <div className="flex items-center justify-center">
                  <Checkbox
                    checked={allSelected}
                    indeterminate={someSelected}
                    disabled={categories.length === 0}
                    onCheckedChange={(checked) => onToggleSelectAll(!!checked)}
                    aria-label={t("categories.selectAllOnPage")}
                  />
                </div>
              </TableHead>
              <TableHead>{t("categories.name")}</TableHead>
              {showVietnamese && <TableHead>{t("categories.vietnamese")}</TableHead>}
              {showProducts && <TableHead className="w-px sm:w-32">{t("categories.products")}</TableHead>}
              {showStatus && <TableHead className="w-px sm:w-40">{t("common.status")}</TableHead>}
              {showDisplayOrder && (
                <TableHead className="w-px sm:w-32">
                  <div className="w-full text-right">{t("categories.displayOrder")}</div>
                </TableHead>
              )}
              <TableHead className="w-12 pr-2 sm:w-16 sm:pr-4">
                <span className="sr-only">{t("common.actions")}</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody className="**:data-[slot=table-cell]:first:w-8">
            {categories.length === 0 ? (
              <TableRow>
                <TableCell colSpan={columnCount} className="h-24 text-center text-muted-foreground">
                  {t("categories.noResults")}
                </TableCell>
              </TableRow>
            ) : (
              <SortableContext items={categoryIds} strategy={verticalListSortingStrategy}>
                {categories.map((category) => (
                  <DraggableCategoryRow
                    key={category.id}
                    category={category}
                    isSelected={selectedSet.has(category.id)}
                    dragDisabled={dragDisabled}
                    reordering={reordering}
                    showVietnamese={showVietnamese}
                    showProducts={showProducts}
                    showStatus={showStatus}
                    showDisplayOrder={showDisplayOrder}
                    onToggleSelect={onToggleSelect}
                    onOrderChange={onOrderChange}
                    onEdit={onEdit}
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

type CategoryPaginationProps = {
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

export function CategoryPagination(props: CategoryPaginationProps) {
  const { t } = useLocale()
  return (
    <TablePagination
      {...props}
      ariaLabel={t("categories.pagination")}
      pageSizeSelectId="category-page-size"
    />
  )
}

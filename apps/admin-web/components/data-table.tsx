"use client"

import * as React from "react"
import {
  columnFilteringFeature,
  columnVisibilityFeature,
  createColumnHelper,
  createFilteredRowModel,
  createPaginatedRowModel,
  createSortedRowModel,
  FlexRender,
  rowPaginationFeature,
  rowSelectionFeature,
  rowSortingFeature,
  tableFeatures,
  useTable,
  type ColumnFiltersState,
  type ColumnVisibilityState,
  type SortingState,
} from "@tanstack/react-table"
import { useIsMobile } from "@/hooks/use-mobile"
import { useCurrency } from "@/components/currency-provider"
import { useLocale } from "@/components/locale-provider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Drawer,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
  DrawerTrigger,
} from "@/components/ui/drawer"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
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
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs"
import { Columns3Icon, ChevronDownIcon, ChevronsLeftIcon, ChevronLeftIcon, ChevronRightIcon, ChevronsRightIcon, ClockIcon, CircleCheckIcon } from "lucide-react"
import { sources, sourceMessageKeys, type Order, type OrderSource, type Source } from "@/lib/dashboard-preview"
import { localeTag, type Translator } from "@/lib/i18n/locale"

// New in v9: declare the features this table uses — anything you don't
// register is tree-shaken out of the bundle.
const features = tableFeatures({
  columnFilteringFeature,
  columnVisibilityFeature,
  rowPaginationFeature,
  rowSelectionFeature,
  rowSortingFeature,
  filteredRowModel: createFilteredRowModel(),
  paginatedRowModel: createPaginatedRowModel(),
  sortedRowModel: createSortedRowModel(),
})

const columnHelper = createColumnHelper<
  typeof features,
  Order
>()
function getColumns(t: Translator, formatPrice: (amountVnd: number) => string) {
  return columnHelper.columns([
  columnHelper.display({
    id: "select",
    header: ({ table }) => (
      <div className="flex items-center justify-center">
        <Checkbox
          checked={table.getIsAllPageRowsSelected()}
          indeterminate={
            table.getIsSomePageRowsSelected() &&
            !table.getIsAllPageRowsSelected()
          }
          onCheckedChange={(value) => table.toggleAllPageRowsSelected(!!value)}
          aria-label={t("common.selectAll")}
        />
      </div>
    ),
    cell: ({ row }) => (
      <div className="flex items-center justify-center">
        <Checkbox
          checked={row.getIsSelected()}
          onCheckedChange={(value) => row.toggleSelected(!!value)}
          aria-label={t("orders.selectItem", { id: row.original.id })}
        />
      </div>
    ),
    enableSorting: false,
    enableHiding: false,
  }),
  columnHelper.accessor("id", {
    header: t("orders.id"),
    cell: ({ row }) => <TableCellViewer item={row.original} />,
    enableHiding: false,
  }),
  columnHelper.accessor("product", { header: t("orders.product") }),
  columnHelper.accessor("source", {
    header: t("orders.source"),
    cell: ({ row }) => <Badge variant="outline">{t(sourceMessageKeys[row.original.source])}</Badge>,
  }),
  columnHelper.accessor("amount", { header: t("orders.amount"), cell: ({ row }) => formatPrice(row.original.amount) }),
  columnHelper.accessor("delivered", {
    header: t("orders.deliveryStatus"),
    cell: ({ row }) => (
      <Badge variant="outline">
        {row.original.delivered
          ? <CircleCheckIcon aria-hidden="true" data-icon="inline-start" className="text-green-700 dark:text-green-400" />
          : <ClockIcon aria-hidden="true" data-icon="inline-start" className="text-amber-700 dark:text-amber-400" />}
        {row.original.delivered ? t("orders.delivered") : t("orders.awaitingDelivery")}
      </Badge>
    ),
  }),
  ])
}
export function DataTable({ data, sourceCounts, scope, onScopeChange }: {
  data: Order[]
  sourceCounts: Record<OrderSource, number>
  scope: Source
  onScopeChange: (scope: Source) => void
}) {
  const { t } = useLocale()
  const { formatPrice } = useCurrency()
  const [rowSelection, setRowSelection] = React.useState({})
  const [columnVisibility, setColumnVisibility] =
    React.useState<ColumnVisibilityState>({})
  const [columnFilters, setColumnFilters] = React.useState<ColumnFiltersState>(
    []
  )
  const [sorting, setSorting] = React.useState<SortingState>([])
  const [pagination, setPagination] = React.useState({
    pageIndex: 0,
    pageSize: 10,
  })
  const columns = React.useMemo(() => getColumns(t, formatPrice), [t, formatPrice])
  const table = useTable({
    features,
    data,
    columns,
    state: {
      sorting,
      columnVisibility,
      rowSelection,
      columnFilters,
      pagination,
    },
    getRowId: (row) => row.id.toString(),
    enableRowSelection: true,
    onRowSelectionChange: setRowSelection,
    onSortingChange: setSorting,
    onColumnFiltersChange: setColumnFilters,
    onColumnVisibilityChange: setColumnVisibility,
    onPaginationChange: setPagination,
  })
  function changeScope(value: unknown) {
    const next = sources.find(source => source === value)
    if (next) {
      setPagination(previous => ({ ...previous, pageIndex: 0 }))
      setRowSelection({})
      onScopeChange(next)
    }
  }
  return (
    <Tabs value={scope} onValueChange={changeScope} className="w-full flex-col justify-start gap-6">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 lg:px-6">
        <Label htmlFor="view-selector" className="sr-only">{t("dashboard.sourceFilter")}</Label>
        <Select value={scope} onValueChange={changeScope} items={sources.map(value => ({ value, label: t(sourceMessageKeys[value]) }))}>
          <SelectTrigger
            className="flex w-fit @4xl/main:hidden"
            size="sm"
            id="view-selector"
          >
            <SelectValue placeholder={t("dashboard.sourceFilter")} />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {sources.map(value => <SelectItem key={value} value={value}>{t(sourceMessageKeys[value])}</SelectItem>)}
            </SelectGroup>
          </SelectContent>
        </Select>
        <TabsList aria-label={t("dashboard.sourceFilter")} className="hidden group-data-horizontal/tabs:h-9 @4xl/main:flex">
          {sources.map(value => (
            <TabsTrigger key={value} value={value} className="px-2">
              {t(sourceMessageKeys[value])}
              {value !== "all" && (
                <Badge variant="secondary" className="h-5 min-w-5 rounded-full bg-muted-foreground/30 px-1 tabular-nums">
                  {sourceCounts[value]}
                </Badge>
              )}
            </TabsTrigger>
          ))}
        </TabsList>
        <div className="flex items-center gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger
              render={<Button variant="outline" className="gap-2" />}
            >
              <Columns3Icon data-icon="inline-start" />
              <span className="hidden lg:inline">{t("common.customizeColumns")}</span>
              <span className="lg:hidden">{t("common.columns")}</span>
              <ChevronDownIcon data-icon="inline-end" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              {table
                .getAllColumns()
                .filter(
                  (column) =>
                    typeof column.accessorFn !== "undefined" &&
                    column.getCanHide()
                )
                .map((column) => {
                  return (
                    <DropdownMenuCheckboxItem
                      key={column.id}
                      className="capitalize"
                      checked={column.getIsVisible()}
                      onCheckedChange={(value) =>
                        column.toggleVisibility(!!value)
                      }
                    >
                      {String(column.columnDef.header)}
                    </DropdownMenuCheckboxItem>
                  )
                })}
            </DropdownMenuContent>
          </DropdownMenu>

        </div>
      </div>
      <TabsContent
        value={scope}
        className="relative flex flex-col gap-4 overflow-auto px-4 lg:px-6"
      >
        <div className="overflow-hidden rounded-lg border">
            <Table>
              <TableHeader>
                {table.getHeaderGroups().map((headerGroup) => (
                  <TableRow key={headerGroup.id}>
                    {headerGroup.headers.map((header) => {
                      return (
                        <TableHead key={header.id} colSpan={header.colSpan}>
                          {header.isPlaceholder ? null : (
                            <FlexRender header={header} />
                          )}
                        </TableHead>
                      )
                    })}
                  </TableRow>
                ))}
              </TableHeader>
              <TableBody className="**:data-[slot=table-cell]:first:w-8">
                {table.getRowModel().rows?.length ? (
                  table.getRowModel().rows.map(row => (
                    <TableRow key={row.id} data-state={row.getIsSelected() && "selected"}>
                      {row.getVisibleCells().map(cell => <TableCell key={cell.id}><FlexRender cell={cell} /></TableCell>)}
                    </TableRow>
                  ))
                ) : (
                  <TableRow>
                    <TableCell
                      colSpan={columns.length}
                      className="h-24 text-center"
                    >
                      {t("orders.empty")}
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
        </div>
        <nav aria-label={t("orders.pagination")} className="flex items-center justify-between px-4">
          <div className="hidden flex-1 text-sm text-muted-foreground lg:flex">
            {t("common.rowsSelected", {
              selected: table.getFilteredSelectedRowModel().rows.length,
              total: table.getFilteredRowModel().rows.length,
            })}
          </div>
          <div className="flex w-full items-center gap-8 lg:w-fit">
            <div className="hidden items-center gap-2 lg:flex">
              <Label htmlFor="rows-per-page" className="text-sm font-medium">
                {t("common.rowsPerPage")}
              </Label>
              <Select
                value={`${table.state.pagination.pageSize}`}
                onValueChange={(value) => {
                  table.setPageSize(Number(value))
                }}
                items={[10, 20, 30, 40, 50].map((pageSize) => ({
                  label: `${pageSize}`,
                  value: `${pageSize}`,
                }))}
              >
                <SelectTrigger size="sm" className="w-20" id="rows-per-page">
                  <SelectValue placeholder={table.state.pagination.pageSize} />
                </SelectTrigger>
                <SelectContent side="top">
                  <SelectGroup>
                    {[10, 20, 30, 40, 50].map((pageSize) => (
                      <SelectItem key={pageSize} value={`${pageSize}`}>
                        {pageSize}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
            <div className="flex w-fit items-center justify-center text-sm font-medium tabular-nums">
              {t("common.page", { page: table.state.pagination.pageIndex + 1, pages: table.getPageCount() })}
            </div>
            <div className="ml-auto flex items-center gap-2 lg:ml-0">
              <Button
                variant="outline"
                className="hidden h-8 w-8 p-0 lg:flex"
                onClick={() => table.setPageIndex(0)}
                disabled={!table.getCanPreviousPage()}
              >
                <span className="sr-only">{t("common.firstPage")}</span>
                <ChevronsLeftIcon
                />
              </Button>
              <Button
                variant="outline"
                className="size-8"
                size="icon"
                onClick={() => table.previousPage()}
                disabled={!table.getCanPreviousPage()}
              >
                <span className="sr-only">{t("common.previousPage")}</span>
                <ChevronLeftIcon
                />
              </Button>
              <Button
                variant="outline"
                className="size-8"
                size="icon"
                onClick={() => table.nextPage()}
                disabled={!table.getCanNextPage()}
              >
                <span className="sr-only">{t("common.nextPage")}</span>
                <ChevronRightIcon
                />
              </Button>
              <Button
                variant="outline"
                className="hidden size-8 lg:flex"
                size="icon"
                onClick={() => table.setPageIndex(table.getPageCount() - 1)}
                disabled={!table.getCanNextPage()}
              >
                <span className="sr-only">{t("common.lastPage")}</span>
                <ChevronsRightIcon
                />
              </Button>
            </div>
          </div>
        </nav>
      </TabsContent>
    </Tabs>
  )
}

function TableCellViewer({ item }: { item: Order }) {
  const isMobile = useIsMobile()
  const { locale, t } = useLocale()
  const { formatPrice } = useCurrency()
  return (
    <Drawer swipeDirection={isMobile ? "down" : "right"}>
      <DrawerTrigger render={<Button variant="link" className="w-fit px-0 text-left text-foreground" />}>
        #{item.id}
      </DrawerTrigger>
      <DrawerContent>
        <DrawerHeader className="gap-1">
          <DrawerTitle>{t("orders.detail", { id: item.id })}</DrawerTitle>
          <DrawerDescription>
            {new Date(item.date + "T00:00:00Z").toLocaleDateString(localeTag(locale), { timeZone: "UTC" })} · {t(sourceMessageKeys[item.source])}
          </DrawerDescription>
        </DrawerHeader>
        <div className="flex flex-col gap-4 px-4 text-sm">
          <p>{item.product}</p>
          <p>{t("orders.paid")} · {formatPrice(item.amount)}</p>
          <p>{item.delivered ? t("orders.delivered") : t("orders.awaitingDelivery")}</p>
        </div>
        <DrawerFooter>
          <DrawerClose render={<Button variant="outline" />}>{t("common.close")}</DrawerClose>
        </DrawerFooter>
      </DrawerContent>
    </Drawer>
  )
}

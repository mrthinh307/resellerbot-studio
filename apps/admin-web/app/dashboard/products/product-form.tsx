"use client"

import { type FormEvent, useRef, useState } from "react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { insertEmojiAtSelection, TelegramEmojiPicker } from "@/components/telegram-emoji-picker"
import { useCurrency } from "@/components/currency-provider"
import { useLocale } from "@/components/locale-provider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Textarea } from "@/components/ui/textarea"
import {
  AdminApiError,
  adminErrorText,
  adminRequestForBot,
  formatVnd,
  jsonRequest,
  type ProductFulfillmentMode,
  type ProductPricingMode,
} from "@/lib/admin-api"

export type CategoryOption = {
  id: number
  name_vi: string
  name_en: string
  is_visible: boolean
}

export type Product = {
  id: number
  category_id: number
  category_name_en: string
  category_name_vi: string
  category_is_visible: boolean
  name_vi: string
  name_en: string
  description_vi: string
  description_en: string
  price_vnd: number
  sort_order: number
  is_visible: boolean
  source_id?: number | null
  source_name?: string | null
  external_product_id?: string | null
  external_product_type?: string | null
  source_price_vnd?: number | null
  stock_quantity?: number | null
  pricing_mode?: ProductPricingMode
  fulfillment_mode?: ProductFulfillmentMode
  unit_cost_vnd?: number | null
  last_synced_at?: string | null
  category_locked?: boolean
}

const MAX_NAME_LENGTH = 120
const MAX_DESCRIPTION_LENGTH = 3000
const MAX_SORT_ORDER = 2147483647

function resolveInitialCategoryId(
  product: Product | null,
  categoryOptions: CategoryOption[],
  defaultCategoryId?: number | null
): string {
  if (product) return String(product.category_id)
  if (defaultCategoryId && categoryOptions.some((option) => option.id === defaultCategoryId)) {
    return String(defaultCategoryId)
  }
  return categoryOptions[0] ? String(categoryOptions[0].id) : ""
}

export function ProductForm({
  botId,
  product,
  categoryOptions,
  defaultCategoryId,
  onClose,
  onSaved,
  onUnauthorized,
}: {
  botId: number
  product: Product | null
  categoryOptions: CategoryOption[]
  defaultCategoryId?: number | null
  onClose: () => void
  onSaved: () => void
  onUnauthorized: () => void
}) {
  const { locale, t } = useLocale()
  const { currency, exchangeRate, formatPrice } = useCurrency()
  const [categoryId, setCategoryId] = useState(() =>
    resolveInitialCategoryId(product, categoryOptions, defaultCategoryId)
  )
  const [nameEn, setNameEn] = useState(product?.name_en ?? "")
  const [nameVi, setNameVi] = useState(product?.name_vi ?? "")
  const [priceVnd, setPriceVnd] = useState(product ? String(product.price_vnd) : "")
  const [sortOrder, setSortOrder] = useState(product ? String(product.sort_order) : "0")
  const [stockQuantity, setStockQuantity] = useState(
    product?.stock_quantity != null ? String(product.stock_quantity) : ""
  )
  const [pricingMode, setPricingMode] = useState<ProductPricingMode>(
    product?.pricing_mode ?? "manual"
  )
  const [fulfillmentMode, setFulfillmentMode] = useState<ProductFulfillmentMode>(
    product?.fulfillment_mode ?? (product?.source_id != null ? "supplier" : "unconfigured")
  )
  const [unitCostVnd, setUnitCostVnd] = useState(
    product?.unit_cost_vnd != null ? String(product.unit_cost_vnd) : ""
  )
  const [descriptionEn, setDescriptionEn] = useState(product?.description_en ?? "")
  const [descriptionVi, setDescriptionVi] = useState(product?.description_vi ?? "")
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)

  const submitting = useRef(false)
  const nameEnRef = useRef<HTMLInputElement>(null)
  const nameViRef = useRef<HTMLInputElement>(null)
  const descriptionEnRef = useRef<HTMLTextAreaElement>(null)
  const descriptionViRef = useRef<HTMLTextAreaElement>(null)

  const categoryItems = categoryOptions.map((option) => ({
    value: String(option.id),
    label: option.is_visible ? option.name_en : `${option.name_en} (${t("products.categoryHidden")})`,
  }))
  if (product && !categoryOptions.some((option) => option.id === product.category_id)) {
    categoryItems.unshift({
      value: String(product.category_id),
      label: product.category_is_visible
        ? product.category_name_en
        : `${product.category_name_en} (${t("products.categoryHidden")})`,
    })
  }

  const isSynced = product?.source_id != null
  const isPriceLocked = isSynced && pricingMode === "markup"

  const pricingModeItems = [
    { value: "markup", label: t("products.pricingModeMarkup") },
    { value: "manual", label: t("products.pricingModeManual") },
  ]

  const fulfillmentModeItems = [
    { value: "unconfigured", label: t("products.fulfillment.unconfigured") },
    { value: "inventory", label: t("products.fulfillment.inventory") },
    { value: "manual", label: t("products.fulfillment.manual") },
  ]

  const trimmedPrice = priceVnd.trim()
  const parsedPrice = /^\d+$/.test(trimmedPrice) ? Number(trimmedPrice) : NaN
  const hasValidPrice = Number.isSafeInteger(parsedPrice) && parsedPrice >= 0

  function applyEmoji(
    currentValue: string,
    setValue: (value: string) => void,
    input: HTMLInputElement | HTMLTextAreaElement | null,
    emoji: string,
    maxLength: number
  ) {
    const { nextValue, nextCursor } = insertEmojiAtSelection(currentValue, input, emoji, maxLength)
    setValue(nextValue)
    requestAnimationFrame(() => {
      if (!input) return
      input.focus()
      input.setSelectionRange(nextCursor, nextCursor)
    })
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return

    const parsedCategoryId = /^\d+$/.test(categoryId) ? Number(categoryId) : 0
    if (!Number.isSafeInteger(parsedCategoryId) || parsedCategoryId <= 0) {
      setError(t("products.categoryRequired"))
      return
    }

    const trimmedNameEn = nameEn.trim()
    const trimmedNameVi = nameVi.trim()
    if (
      !trimmedNameEn ||
      !trimmedNameVi ||
      trimmedNameEn.length > MAX_NAME_LENGTH ||
      trimmedNameVi.length > MAX_NAME_LENGTH
    ) {
      setError(t("products.enterName"))
      return
    }

    if (!hasValidPrice) {
      setError(t("products.validPrice"))
      return
    }

    const trimmedSortOrder = sortOrder.trim()
    const parsedSortOrder = /^\d+$/.test(trimmedSortOrder) ? Number(trimmedSortOrder) : NaN
    if (!Number.isSafeInteger(parsedSortOrder) || parsedSortOrder < 0 || parsedSortOrder > MAX_SORT_ORDER) {
      setError(t("products.invalidDisplayOrder"))
      return
    }

    const trimmedStock = stockQuantity.trim()
    let parsedStock: number | undefined
    if (!isSynced && trimmedStock !== "") {
      parsedStock = /^\d+$/.test(trimmedStock) ? Number(trimmedStock) : NaN
      if (!Number.isSafeInteger(parsedStock) || parsedStock < 0 || parsedStock > MAX_SORT_ORDER) {
        setError(t("products.invalidStockQuantity"))
        return
      }
    }

    const trimmedDescriptionEn = descriptionEn.trim()
    const trimmedDescriptionVi = descriptionVi.trim()
    if (
      trimmedDescriptionEn.length > MAX_DESCRIPTION_LENGTH ||
      trimmedDescriptionVi.length > MAX_DESCRIPTION_LENGTH
    ) {
      setError(t("products.descriptionTooLong"))
      return
    }

    const trimmedUnitCost = unitCostVnd.trim()
    let parsedUnitCost: number | null = null
    if (!isSynced && trimmedUnitCost !== "") {
      parsedUnitCost = /^\d+$/.test(trimmedUnitCost) ? Number(trimmedUnitCost) : NaN
      if (!Number.isSafeInteger(parsedUnitCost) || parsedUnitCost < 0) {
        setError(t("products.invalidUnitCost"))
        return
      }
    }

    const payload: Record<string, unknown> = {
      category_id: parsedCategoryId,
      name_vi: trimmedNameVi,
      name_en: trimmedNameEn,
      description_vi: trimmedDescriptionVi,
      description_en: trimmedDescriptionEn,
      price_vnd: parsedPrice,
      sort_order: parsedSortOrder,
    }
    if (isSynced) {
      payload.pricing_mode = pricingMode
    } else {
      payload.fulfillment_mode = fulfillmentMode
      payload.unit_cost_vnd = parsedUnitCost
      if (parsedStock !== undefined) {
        payload.stock_quantity = parsedStock
      } else if (product?.stock_quantity != null) {
        payload.stock_quantity = null
      }
    }

    submitting.current = true
    setSaving(true)
    setError("")
    try {
      await adminRequestForBot(
        botId,
        product ? `/products/${product.id}` : "/products",
        jsonRequest(product ? "PUT" : "POST", payload)
      )
      toast.success(t(product ? "products.saved" : "products.createdHidden"))
      onSaved()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) onUnauthorized()
      else setError(adminErrorText(failure, t))
    } finally {
      submitting.current = false
      setSaving(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => { if (!open && !submitting.current) onClose() }}>
      <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-lg" showCloseButton={!saving}>
        <SheetHeader>
          <SheetTitle>{product ? t("products.edit") : t("products.add")}</SheetTitle>
          <SheetDescription>
            {product
              ? t("products.editDescription")
              : t("products.addDescription")}
          </SheetDescription>
        </SheetHeader>
        <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error && <AdminNotice error>{error}</AdminNotice>}
              {isSynced && product && (
                <div className="space-y-2 rounded-lg border bg-muted/30 p-3">
                  <p className="text-xs font-medium text-muted-foreground">
                    {t("products.supplierInfoTitle")}
                  </p>
                  <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                    <div>
                      <span className="text-muted-foreground">{t("products.supplierSource")}: </span>
                      <span className="font-medium text-foreground">
                        {product.source_name ?? t("botSource.supplierSource")}
                      </span>
                    </div>
                    <div>
                      <span className="text-muted-foreground">{t("products.externalId")}: </span>
                      <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px] text-foreground">
                        {product.external_product_id ?? "—"}
                      </code>
                    </div>
                    <div>
                      <span className="text-muted-foreground">{t("products.supplierCost")}: </span>
                      <span className="font-medium tabular-nums text-foreground">
                        {product.source_price_vnd != null ? formatPrice(product.source_price_vnd) : "—"}
                      </span>
                    </div>
                    <div>
                      <span className="text-muted-foreground">{t("products.currentStock")}: </span>
                      <span className="font-medium tabular-nums text-foreground">
                        {product.stock_quantity != null
                          ? product.stock_quantity === 0
                            ? t("products.outOfStock")
                            : t("products.inStock", { count: product.stock_quantity })
                          : "—"}
                      </span>
                    </div>
                    <div className="col-span-2 flex items-center gap-2 pt-1">
                      <span className="text-muted-foreground">{t("products.fulfillmentMode")}:</span>
                      <Badge variant="secondary">{t("products.fulfillment.supplier")}</Badge>
                    </div>
                  </div>
                </div>
              )}
              <Field>
                <FieldLabel htmlFor="product-category">{t("products.category")}</FieldLabel>
                <Select
                  value={categoryId}
                  items={categoryItems}
                  disabled={saving || categoryItems.length === 0}
                  onValueChange={(value) => { if (value !== null) setCategoryId(value) }}
                >
                  <SelectTrigger id="product-category" className="w-full">
                    <SelectValue placeholder={t("products.selectCategory")} />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {categoryItems.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
              <Field>
                <FieldLabel htmlFor="product-name-en">{t("products.englishName")}</FieldLabel>
                <div className="flex items-center gap-2">
                  <Input
                    ref={nameEnRef}
                    id="product-name-en"
                    name="name_en"
                    className="flex-1"
                    value={nameEn}
                    onChange={(event) => setNameEn(event.target.value)}
                    maxLength={MAX_NAME_LENGTH}
                    required
                  />
                  <TelegramEmojiPicker
                    label={t("products.insertEmojiEnglish")}
                    disabled={saving}
                    onSelect={(emoji) => applyEmoji(nameEn, setNameEn, nameEnRef.current, emoji, MAX_NAME_LENGTH)}
                  />
                </div>
              </Field>
              <Field>
                <FieldLabel htmlFor="product-name-vi">{t("products.vietnameseName")}</FieldLabel>
                <div className="flex items-center gap-2">
                  <Input
                    ref={nameViRef}
                    id="product-name-vi"
                    name="name_vi"
                    lang="vi"
                    className="flex-1"
                    value={nameVi}
                    onChange={(event) => setNameVi(event.target.value)}
                    maxLength={MAX_NAME_LENGTH}
                    required
                  />
                  <TelegramEmojiPicker
                    label={t("products.insertEmojiVietnamese")}
                    disabled={saving}
                    onSelect={(emoji) => applyEmoji(nameVi, setNameVi, nameViRef.current, emoji, MAX_NAME_LENGTH)}
                  />
                </div>
              </Field>
              {isSynced && (
                <Field>
                  <FieldLabel htmlFor="product-pricing-mode">{t("products.pricingMode")}</FieldLabel>
                  <Select
                    value={pricingMode}
                    items={pricingModeItems}
                    disabled={saving}
                    onValueChange={(value) => {
                      if (value === "manual" || value === "markup") {
                        setPricingMode(value)
                        if (value === "markup" && product) {
                          setPriceVnd(String(product.price_vnd))
                        }
                      }
                    }}
                  >
                    <SelectTrigger id="product-pricing-mode" className="w-full">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {pricingModeItems.map((item) => (
                          <SelectItem key={item.value} value={item.value}>
                            {item.label}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </Field>
              )}
              <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
                <Field>
                  <FieldLabel htmlFor="product-price-vnd">{t("products.priceVnd")}</FieldLabel>
                  <Input
                    id="product-price-vnd"
                    name="price_vnd"
                    type="number"
                    min={0}
                    step={1}
                    disabled={saving || isPriceLocked}
                    readOnly={isPriceLocked}
                    value={priceVnd}
                    onChange={(event) => setPriceVnd(event.target.value)}
                    required
                  />
                  <FieldDescription>
                    {isPriceLocked
                      ? t("products.markupPricingNote")
                      : hasValidPrice
                        ? currency !== "VND" && exchangeRate !== null
                          ? `${formatVnd(parsedPrice, locale)} (≈ ${formatPrice(parsedPrice)})`
                          : formatVnd(parsedPrice, locale)
                        : t("products.priceWholeNumber")}
                  </FieldDescription>
                </Field>
                <Field>
                  <FieldLabel htmlFor="product-sort-order">{t("products.displayOrder")}</FieldLabel>
                  <Input
                    id="product-sort-order"
                    name="sort_order"
                    type="number"
                    min={0}
                    max={MAX_SORT_ORDER}
                    step={1}
                    value={sortOrder}
                    onChange={(event) => setSortOrder(event.target.value)}
                    required
                  />
                  <FieldDescription>{t("products.lowerNumbersFirst")}</FieldDescription>
                </Field>
              </div>
              {!isSynced && (
                <>
                  <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
                    <Field>
                      <FieldLabel htmlFor="product-fulfillment-mode">{t("products.fulfillmentMode")}</FieldLabel>
                      <Select
                        value={fulfillmentMode}
                        items={fulfillmentModeItems}
                        disabled={saving}
                        onValueChange={(value) => {
                          if (value === "unconfigured" || value === "inventory" || value === "manual") {
                            setFulfillmentMode(value)
                          }
                        }}
                      >
                        <SelectTrigger id="product-fulfillment-mode" className="w-full">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            {fulfillmentModeItems.map((item) => (
                              <SelectItem key={item.value} value={item.value}>
                                {item.label}
                              </SelectItem>
                            ))}
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                      <FieldDescription>{t("products.fulfillmentModeHelp")}</FieldDescription>
                    </Field>
                    <Field>
                      <FieldLabel htmlFor="product-unit-cost-vnd">{t("products.unitCostVnd")}</FieldLabel>
                      <Input
                        id="product-unit-cost-vnd"
                        name="unit_cost_vnd"
                        type="number"
                        min={0}
                        step={1}
                        placeholder={t("products.unitCostPlaceholder")}
                        value={unitCostVnd}
                        disabled={saving}
                        onChange={(event) => setUnitCostVnd(event.target.value)}
                      />
                      <FieldDescription>{t("products.unitCostHelp")}</FieldDescription>
                    </Field>
                  </div>
                  <Field>
                    <FieldLabel htmlFor="product-stock-quantity">{t("products.stockQuantity")}</FieldLabel>
                    <Input
                      id="product-stock-quantity"
                      name="stock_quantity"
                      type="number"
                      min={0}
                      max={MAX_SORT_ORDER}
                      step={1}
                      placeholder={t("products.stockQuantityPlaceholder")}
                      value={stockQuantity}
                      disabled={saving}
                      onChange={(event) => setStockQuantity(event.target.value)}
                    />
                    <FieldDescription>{t("products.stockQuantityHelp")}</FieldDescription>
                  </Field>
                </>
              )}
              <Field>
                <div className="flex items-center justify-between gap-2">
                  <FieldLabel htmlFor="product-description-en">{t("products.telegramDescription")}</FieldLabel>
                  <TelegramEmojiPicker
                    label={t("products.insertEmojiEnglish")}
                    disabled={saving}
                    onSelect={(emoji) =>
                      applyEmoji(
                        descriptionEn,
                        setDescriptionEn,
                        descriptionEnRef.current,
                        emoji,
                        MAX_DESCRIPTION_LENGTH
                      )
                    }
                  />
                </div>
                <Textarea
                  ref={descriptionEnRef}
                  id="product-description-en"
                  name="description_en"
                  value={descriptionEn}
                  onChange={(event) => setDescriptionEn(event.target.value)}
                  maxLength={MAX_DESCRIPTION_LENGTH}
                />
              </Field>
              <Field>
                <div className="flex items-center justify-between gap-2">
                  <FieldLabel htmlFor="product-description-vi">{t("products.vietnameseDescription")}</FieldLabel>
                  <TelegramEmojiPicker
                    label={t("products.insertEmojiVietnamese")}
                    disabled={saving}
                    onSelect={(emoji) =>
                      applyEmoji(
                        descriptionVi,
                        setDescriptionVi,
                        descriptionViRef.current,
                        emoji,
                        MAX_DESCRIPTION_LENGTH
                      )
                    }
                  />
                </div>
                <Textarea
                  ref={descriptionViRef}
                  id="product-description-vi"
                  name="description_vi"
                  lang="vi"
                  value={descriptionVi}
                  onChange={(event) => setDescriptionVi(event.target.value)}
                  maxLength={MAX_DESCRIPTION_LENGTH}
                />
              </Field>
              <div className="rounded-lg border bg-muted/30 p-3">
                <p className="text-xs font-medium text-muted-foreground">{t("products.storefrontPreview")}</p>
                <div className="mt-2 rounded-md border bg-background px-3 py-2 text-center text-sm font-medium shadow-xs">
                  {nameEn.trim() || t("products.defaultName")} · {formatPrice(hasValidPrice ? parsedPrice : 0)}
                </div>
              </div>
            </FieldGroup>
          </div>
          <SheetFooter className="border-t">
            <Button type="submit" disabled={saving}>{saving ? t("common.saving") : t("common.save")}</Button>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("common.cancel")}</Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}

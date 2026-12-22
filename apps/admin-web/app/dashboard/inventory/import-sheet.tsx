"use client"

import { type FormEvent, useEffect, useMemo, useRef, useState } from "react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Textarea } from "@/components/ui/textarea"
import {
  AdminApiError,
  adminErrorText,
  importInventory,
  type InventoryImportResponse,
  type InventoryProductItem,
} from "@/lib/admin-api"

const MAX_LINES = 500

function signInAgain() {
  window.location.replace("/login")
}

export function ImportInventorySheet({
  botId,
  products,
  initialProductId,
  onClose,
  onImported,
}: {
  botId: number
  products: InventoryProductItem[]
  initialProductId: string | null
  onClose: () => void
  onImported: () => void
}) {
  const { locale, t } = useLocale()
  const [productId, setProductId] = useState(
    initialProductId ?? products[0]?.product_id ?? "",
  )
  const [unitCostVnd, setUnitCostVnd] = useState("")
  const [batchKey, setBatchKey] = useState(() => `batch-${new Date().toISOString().slice(0, 10)}`)
  const [rawLines, setRawLines] = useState("")
  const [error, setError] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<InventoryImportResponse | null>(null)
  const submittingRef = useRef(false)

  useEffect(() => {
    return () => {
      setRawLines("")
    }
  }, [])

  const nonEmptyLines = useMemo(
    () =>
      rawLines
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter((line) => line.length > 0),
    [rawLines],
  )
  const overLimit = nonEmptyLines.length > MAX_LINES

  const productItems = products.map((p) => ({
    value: p.product_id,
    label: locale === "vi" ? p.product_name_vi : p.product_name_en,
  }))

  function handleClose() {
    if (submittingRef.current) return
    setRawLines("")
    onClose()
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submittingRef.current) return
    setError("")
    setResult(null)

    if (!productId) {
      setError(t("inventory.productRequired"))
      return
    }
    const costTrimmed = unitCostVnd.trim()
    if (!/^\d+$/.test(costTrimmed)) {
      setError(t("inventory.invalidUnitCost"))
      return
    }
    const batchTrimmed = batchKey.trim()
    if (!batchTrimmed) {
      setError(t("inventory.batchKeyRequired"))
      return
    }
    if (nonEmptyLines.length === 0) {
      setError(t("inventory.linesRequired"))
      return
    }
    if (overLimit) {
      setError(t("inventory.maxLinesExceeded", { max: MAX_LINES }))
      return
    }

    const linesToSend = nonEmptyLines
    submittingRef.current = true
    setSubmitting(true)
    try {
      const response = await importInventory(botId, {
        product_id: productId,
        lines: linesToSend,
        unit_cost_vnd: costTrimmed,
        batch_key: batchTrimmed,
      })
      // Clear secret plaintext immediately on save
      setRawLines("")
      setResult(response)
      toast.success(
        t("inventory.importSuccess", { count: response.imported_count }),
      )
      onImported()
    } catch (failure) {
      setRawLines("")
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      setError(adminErrorText(failure, t))
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => { if (!open) handleClose() }}>
      <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-lg" showCloseButton={!submitting}>
        <SheetHeader>
          <SheetTitle>{t("inventory.importTitle")}</SheetTitle>
          <SheetDescription>{t("inventory.importDescription")}</SheetDescription>
        </SheetHeader>

        <form onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error ? <AdminNotice error>{error}</AdminNotice> : null}

              {result ? (
                <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs">
                  <p className="font-medium text-emerald-900 dark:text-emerald-200">
                    {t("inventory.importSummaryTitle", { batch: result.batch_key })}
                  </p>
                  <div className="mt-1.5 flex flex-wrap gap-2">
                    <Badge variant="secondary">
                      {t("inventory.importedCount", { count: result.imported_count })}
                    </Badge>
                    <Badge variant="outline">
                      {t("inventory.duplicateCount", { count: result.duplicate_count })}
                    </Badge>
                    <Badge variant="outline">
                      {t("inventory.skippedCount", { count: result.skipped_empty_count })}
                    </Badge>
                    <Badge variant="outline">
                      {t("inventory.totalAvailableCount", { count: result.total_available })}
                    </Badge>
                  </div>
                </div>
              ) : null}

              <Field>
                <FieldLabel htmlFor="inv-product">{t("orders.product")}</FieldLabel>
                <Select
                  value={productId}
                  items={productItems}
                  disabled={submitting}
                  onValueChange={(value) => { if (value !== null) setProductId(value) }}
                >
                  <SelectTrigger id="inv-product" className="w-full">
                    <SelectValue placeholder={t("inventory.selectProduct")} />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {productItems.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field>
                  <FieldLabel htmlFor="inv-unit-cost">{t("inventory.unitCostVnd")}</FieldLabel>
                  <Input
                    id="inv-unit-cost"
                    inputMode="numeric"
                    value={unitCostVnd}
                    disabled={submitting}
                    onChange={(event) => setUnitCostVnd(event.target.value)}
                    placeholder={t("inventory.unitCostPlaceholder")}
                  />
                  <FieldDescription>{t("inventory.unitCostHint")}</FieldDescription>
                </Field>
                <Field>
                  <FieldLabel htmlFor="inv-batch-key">{t("inventory.batchKey")}</FieldLabel>
                  <Input
                    id="inv-batch-key"
                    value={batchKey}
                    disabled={submitting}
                    maxLength={64}
                    onChange={(event) => setBatchKey(event.target.value)}
                    placeholder={t("inventory.batchKeyPlaceholder")}
                  />
                  <FieldDescription>{t("inventory.batchKeyHint")}</FieldDescription>
                </Field>
              </div>

              <Field>
                <div className="flex items-center justify-between gap-2">
                  <FieldLabel htmlFor="inv-lines">{t("inventory.linesLabel")}</FieldLabel>
                  <Badge variant={overLimit ? "destructive" : "outline"} className="tabular-nums">
                    {t("inventory.linesCount", { count: nonEmptyLines.length, max: MAX_LINES })}
                  </Badge>
                </div>
                <Textarea
                  id="inv-lines"
                  rows={10}
                  value={rawLines}
                  disabled={submitting}
                  onChange={(event) => setRawLines(event.target.value)}
                  placeholder={t("inventory.linesPlaceholder")}
                  className="font-mono text-xs"
                  autoComplete="off"
                />
                <FieldDescription>{t("inventory.linesHint")}</FieldDescription>
              </Field>
            </FieldGroup>
          </div>

          <SheetFooter className="border-t">
            <Button type="submit" disabled={submitting || overLimit}>
              {submitting ? t("common.saving") : t("inventory.importSubmit")}
            </Button>
            <Button type="button" variant="outline" disabled={submitting} onClick={handleClose}>
              {t("common.close")}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}

"use client"

import { useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import {
  AdminApiError,
  adminErrorText,
  adminRequestForBot,
  jsonRequest,
  type BotConfigResponse,
  type BotConfigUpdatePayload,
} from "@/lib/admin-api"
import { useLocale } from "@/components/locale-provider"

export function CategoryGridSettingsSheet({
  botId,
  onOpenChange,
}: {
  botId: number
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useLocale()
  const router = useRouter()
  const [rows, setRows] = useState("")
  const [columns, setColumns] = useState("")
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [retryCount, setRetryCount] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadSettings() {
      try {
        const config = await adminRequestForBot<BotConfigResponse>(
          botId,
          `/bots/${botId}/config`,
          { signal: controller.signal },
        )
        if (controller.signal.aborted) return
        setRows(String(config.settings.catalog_category_rows))
        setColumns(String(config.settings.catalog_category_columns))
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) {
          router.replace("/login")
          return
        }
        setError(adminErrorText(failure, t))
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }

    void loadSettings()
    return () => controller.abort()
  }, [botId, retryCount, router, t])

  function handleOpenChange(nextOpen: boolean) {
    if (nextOpen || saving) return
    onOpenChange(false)
  }

  function retryLoad() {
    setRows("")
    setColumns("")
    setError(null)
    setLoading(true)
    setRetryCount((count) => count + 1)
  }

  async function saveSettings() {
    const rowValue = rows.trim()
    const columnValue = columns.trim()
    if (!/^\d+$/.test(rowValue) || !/^\d+$/.test(columnValue)) {
      setError(t("categories.gridInvalid"))
      return
    }

    const rowCount = Number(rowValue)
    const columnCount = Number(columnValue)
    if (
      !Number.isSafeInteger(rowCount) ||
      !Number.isSafeInteger(columnCount) ||
      rowCount < 1 ||
      rowCount > 100 ||
      columnCount < 1 ||
      columnCount > 10 ||
      rowCount * columnCount > 100
    ) {
      setError(t("categories.gridInvalid"))
      return
    }

    setSaving(true)
    setError(null)
    try {
      const latest = await adminRequestForBot<BotConfigResponse>(
        botId,
        `/bots/${botId}/config`,
      )
      const payload: BotConfigUpdatePayload = {
        ...latest.settings,
        owner_telegram_id: latest.owner_telegram_id,
        catalog_category_rows: rowCount,
        catalog_category_columns: columnCount,
      }
      const saved = await adminRequestForBot<BotConfigResponse>(
        botId,
        `/bots/${botId}/config`,
        jsonRequest("PUT", payload),
      )
      setRows(String(saved.settings.catalog_category_rows))
      setColumns(String(saved.settings.catalog_category_columns))
      toast.success(t("categories.gridSaved"))
      onOpenChange(false)
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        router.replace("/login")
        return
      }
      setError(adminErrorText(failure, t))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Sheet open onOpenChange={handleOpenChange}>
      <SheetContent
        className="data-[side=right]:w-full sm:data-[side=right]:max-w-md"
        showCloseButton={!saving}
      >
        <SheetHeader>
          <SheetTitle>{t("categories.gridTitle")}</SheetTitle>
          <SheetDescription>{t("categories.gridDescription")}</SheetDescription>
        </SheetHeader>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
          {error && (
            <AdminNotice error>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>{error}</span>
                {loading === false && rows.length === 0 && (
                  <Button size="sm" variant="outline" onClick={retryLoad}>
                    {t("botConfig.retry")}
                  </Button>
                )}
              </div>
            </AdminNotice>
          )}

          {loading ? (
            <div className="mt-4 space-y-3">
              <Skeleton className="h-14 w-full" />
              <Skeleton className="h-14 w-full" />
            </div>
          ) : rows.length > 0 ? (
            <FieldGroup className="mt-4">
              <Field>
                <FieldLabel htmlFor="catalog-category-rows">{t("categories.gridRows")}</FieldLabel>
                <Input
                  id="catalog-category-rows"
                  type="number"
                  inputMode="numeric"
                  aria-describedby="category-grid-help"
                  min={1}
                  max={100}
                  step={1}
                  disabled={saving}
                  value={rows}
                  onChange={(event) => setRows(event.target.value)}
                />
              </Field>

              <Field>
                <FieldLabel htmlFor="catalog-category-columns">
                  {t("categories.gridColumns")}
                </FieldLabel>
                <Input
                  id="catalog-category-columns"
                  type="number"
                  inputMode="numeric"
                  aria-describedby="category-grid-help"
                  min={1}
                  max={10}
                  step={1}
                  disabled={saving}
                  value={columns}
                  onChange={(event) => setColumns(event.target.value)}
                />
              </Field>
              <FieldDescription id="category-grid-help">{t("categories.gridHelp")}</FieldDescription>
            </FieldGroup>
          ) : null}
        </div>

        <SheetFooter className="border-t">
          <Button
            type="button"
            variant="outline"
            disabled={saving}
            onClick={() => onOpenChange(false)}
          >
            {t("common.cancel")}
          </Button>
          <Button type="button" disabled={loading || saving || rows.length === 0} onClick={() => void saveSettings()}>
            {saving ? t("common.saving") : t("categories.gridSave")}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}

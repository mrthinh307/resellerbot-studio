"use client"

import { useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import { Field, FieldContent, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { AdminApiError, adminErrorText, adminRequestForBot, jsonRequest, type BotConfigResponse, type BotConfigUpdatePayload } from "@/lib/admin-api"

export function ProductTelegramSettingsSheet({
  botId,
  onOpenChange,
}: {
  botId: number
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useLocale()
  const router = useRouter()
  const [showOutOfStockProducts, setShowOutOfStockProducts] = useState<boolean | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [retryCount, setRetryCount] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadSettings() {
      try {
        const config = await adminRequestForBot<BotConfigResponse>(botId, `/bots/${botId}/config`, {
          signal: controller.signal,
        })
        if (!controller.signal.aborted) {
          setShowOutOfStockProducts(config.settings.show_out_of_stock_products)
        }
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

  function handleOpenChange(open: boolean) {
    if (!open && !saving) onOpenChange(false)
  }

  async function saveSettings() {
    if (showOutOfStockProducts === null) return
    setSaving(true)
    setError(null)
    try {
      const latest = await adminRequestForBot<BotConfigResponse>(botId, `/bots/${botId}/config`)
      const payload: BotConfigUpdatePayload = {
        ...latest.settings,
        owner_telegram_id: latest.owner_telegram_id,
        show_out_of_stock_products: showOutOfStockProducts,
      }
      const saved = await adminRequestForBot<BotConfigResponse>(
        botId,
        `/bots/${botId}/config`,
        jsonRequest("PUT", payload),
      )
      setShowOutOfStockProducts(saved.settings.show_out_of_stock_products)
      toast.success(t("products.stockVisibilitySaved"))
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
          <SheetTitle>{t("products.telegramSettingsTitle")}</SheetTitle>
          <SheetDescription>{t("products.telegramSettingsDescription")}</SheetDescription>
        </SheetHeader>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
          {error && (
            <AdminNotice error>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>{error}</span>
                {!loading && showOutOfStockProducts === null && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      setError(null)
                      setLoading(true)
                      setRetryCount((count) => count + 1)
                    }}
                  >
                    {t("botConfig.retry")}
                  </Button>
                )}
              </div>
            </AdminNotice>
          )}

          {loading ? (
            <div className="mt-4 space-y-3">
              <Skeleton className="h-14 w-full" />
            </div>
          ) : showOutOfStockProducts !== null ? (
            <Field orientation="horizontal" className="mt-4 items-start justify-between rounded-lg border px-3 py-3">
              <FieldContent>
                <FieldLabel htmlFor="product-show-out-of-stock">
                  {t("products.showOutOfStock")}
                </FieldLabel>
                <FieldDescription>{t("products.showOutOfStockDescription")}</FieldDescription>
              </FieldContent>
              <Switch
                id="product-show-out-of-stock"
                checked={showOutOfStockProducts}
                disabled={saving}
                onCheckedChange={setShowOutOfStockProducts}
              />
            </Field>
          ) : null}
        </div>

        <SheetFooter className="grid grid-cols-2 border-t">
          <Button
            type="button"
            variant="outline"
            disabled={saving}
            onClick={() => onOpenChange(false)}
          >
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            disabled={loading || saving || showOutOfStockProducts === null}
            onClick={() => void saveSettings()}
          >
            {saving ? t("common.saving") : t("products.telegramSettingsSave")}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}

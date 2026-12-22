"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"
import { BotIcon, RotateCcwIcon, SaveIcon, WifiIcon } from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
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
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Separator } from "@/components/ui/separator"
import { bankingPath, botsPath, menuPath } from "@/lib/admin-navigation"

import { useBotConfig } from "./bot-config-store"

const TELEGRAM_STATUS_META = {
  verified: {
    dotClass: "bg-emerald-500",
    labelKey: "botConfig.statusVerified",
  },
  invalid: {
    dotClass: "bg-destructive",
    labelKey: "botConfig.statusInvalid",
  },
  unverified: {
    dotClass: "bg-amber-500",
    labelKey: "botConfig.statusUnverified",
  },
} as const

export function BotConfigHeader() {
  const { t } = useLocale()
  const {
    botId,
    botName,
    botSlug,
    telegramUsername,
    telegramVerification,
    sources,
    state,
    loading,
    saving,
    verifying,
    resetting,
    isDirty,
    testTelegramConnection,
    saveConfig,
    resetDefaults,
  } = useBotConfig()

  const pathname = usePathname()
  if (pathname === menuPath || pathname === bankingPath) return null

  const actionsDisabled = loading || saving || verifying || resetting || botId === null
  const telegramStatus = TELEGRAM_STATUS_META[telegramVerification]
  const sourceCount = sources.length
  const currencyLabel = t(
    state.baseCurrency === "usd_only" ? "botConfig.currencyUsdOnly" : "botConfig.currencyByLanguage",
  )

  return (
    <Card>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <BotIcon className="size-5" />
            </div>
            <div className="flex flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="font-heading text-lg font-semibold tracking-tight text-foreground">
                  {t("botConfig.title")}
                </h1>
                {botName ? (
                  <Badge variant="outline">
                    {botName}
                    {telegramUsername
                      ? ` (@${telegramUsername})`
                      : botSlug
                        ? ` · ${botSlug}`
                        : ""}
                  </Badge>
                ) : null}
              </div>
              <p className="text-sm text-muted-foreground">{t("botConfig.description")}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <AlertDialog>
              <AlertDialogTrigger
                render={
                  <Button variant="outline" size="sm" disabled={actionsDisabled}>
                    <RotateCcwIcon className="size-3.5" />
                    {t("botConfig.resetDefaults")}
                  </Button>
                }
              />
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>{t("botConfig.resetTitle")}</AlertDialogTitle>
                  <AlertDialogDescription>
                    {t("botConfig.resetDescription")}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
                  <AlertDialogAction variant="destructive" onClick={() => void resetDefaults()}>
                    {t("botConfig.resetDefaults")}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>

            <Button size="sm" disabled={actionsDisabled} onClick={() => void saveConfig()}>
              <SaveIcon className="size-3.5" />
              {saving ? t("common.saving") : t("botConfig.save")}
              {isDirty && !saving ? (
                <span className="ml-0.5 inline-flex items-center gap-1 text-xs opacity-90">
                  <span className="size-1.5 rounded-full bg-amber-300" aria-hidden="true" />
                  ({t("botConfig.unsaved")})
                </span>
              ) : null}
            </Button>
          </div>
        </div>

        {botId === null ? (
          <AdminNotice>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span>{t("botConfig.noActiveBot")}</span>
              <Button size="sm" variant="outline" nativeButton={false} render={<Link href={botsPath} />}>
                {t("bots.goToBots")}
              </Button>
            </div>
          </AdminNotice>
        ) : (
          <>
            <Separator />

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1 text-sm">
              <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-muted-foreground">
                <div className="flex items-center gap-2">
                  <span>{t("botConfig.telegram")}</span>
                  <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
                    <span
                      className={`size-2 rounded-full ${telegramStatus.dotClass}`}
                      aria-hidden="true"
                    />
                    {t(telegramStatus.labelKey)}
                    {telegramUsername && telegramVerification === "verified" ? (
                      <span className="text-xs text-muted-foreground">@{telegramUsername}</span>
                    ) : null}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <span>{t("botConfig.sources")}</span>
                  <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
                    <span
                      className={`size-2 rounded-full ${
                        sourceCount > 0 ? "bg-emerald-500" : "bg-muted-foreground/50"
                      }`}
                      aria-hidden="true"
                    />
                    {sourceCount > 0
                      ? t("botConfig.sourceConnectedCount", { count: sourceCount })
                      : t("botConfig.notConnected")}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <span>{t("botConfig.currency")}</span>
                  <span className="font-medium text-foreground">{currencyLabel}</span>
                </div>
              </div>

              <Button
                variant="outline"
                size="sm"
                disabled={actionsDisabled}
                onClick={() => void testTelegramConnection()}
              >
                <WifiIcon className="size-3.5" />
                {verifying ? t("botConfig.verifying") : t("botConfig.testTelegram")}
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}

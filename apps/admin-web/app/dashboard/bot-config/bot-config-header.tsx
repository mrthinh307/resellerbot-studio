"use client"

import { BotIcon, RotateCcwIcon, SaveIcon, WifiIcon } from "lucide-react"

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
import { useLocale } from "@/components/locale-provider"
import { Card, CardContent } from "@/components/ui/card"
import { Separator } from "@/components/ui/separator"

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
  const { state, isDirty, testTelegramConnection, saveConfig, resetDefaults } = useBotConfig()

  const telegramStatus = TELEGRAM_STATUS_META[state.telegramVerified]
  const sourceCount = state.sources.length
  const currencyLabel = t(
    state.baseCurrency === "usd_only" ? "botConfig.currencyUsdOnly" : "botConfig.currencyByLanguage"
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
                <Badge variant="outline">{t("botConfig.preview")}</Badge>
              </div>
              <p className="text-sm text-muted-foreground">
                {t("botConfig.description")}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <AlertDialog>
              <AlertDialogTrigger
                render={
                  <Button variant="outline" size="sm">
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
                  <AlertDialogAction variant="destructive" onClick={resetDefaults}>
                    {t("botConfig.resetDefaults")}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>

            <Button size="sm" onClick={saveConfig}>
              <SaveIcon className="size-3.5" />
              {t("botConfig.save")}
              {isDirty ? (
                <span className="ml-0.5 inline-flex items-center gap-1 text-xs opacity-90">
                  <span className="size-1.5 rounded-full bg-amber-300" aria-hidden="true" />
                  ({t("botConfig.unsaved")})
                </span>
              ) : null}
            </Button>
          </div>
        </div>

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
                {sourceCount > 0 ? t("botConfig.sourceConnectedCount", { count: sourceCount }) : t("botConfig.notConnected")}
              </span>
            </div>

            <div className="flex items-center gap-2">
              <span>{t("botConfig.currency")}</span>
              <span className="font-medium text-foreground">{currencyLabel}</span>
            </div>
          </div>

          <Button variant="outline" size="sm" onClick={testTelegramConnection}>
            <WifiIcon className="size-3.5" />
            {t("botConfig.testTelegram")}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

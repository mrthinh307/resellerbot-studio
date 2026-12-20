"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import {
  ArrowRightIcon,
  BotIcon,
  CheckCircle2Icon,
  CircleIcon,
  ListChecksIcon,
  PackageIcon,
  RocketIcon,
  Settings2Icon,
  StoreIcon,
} from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
  AdminApiError,
  adminErrorText,
  adminRequestForBot,
  type BotConfigResponse,
  type BotStatus,
  type SetupStepKey,
} from "@/lib/admin-api"
import {
  botSourcePath,
  botsPath,
  categoryPath,
  menuPath,
  productPath,
  shopContentPath,
} from "@/lib/admin-navigation"
import type { MessageKey } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

function statusBadgeVariant(status: BotStatus): "default" | "secondary" | "destructive" | "outline" {
  if (status === "active") return "default"
  if (status === "error") return "destructive"
  if (status === "paused") return "outline"
  return "secondary"
}

function statusTranslationKey(status: BotStatus): MessageKey {
  if (status === "active") return "bots.status.active"
  if (status === "paused") return "bots.status.paused"
  if (status === "error") return "bots.status.error"
  return "bots.status.draft"
}

const STEP_ICON: Record<SetupStepKey, typeof BotIcon> = {
  bot_token: BotIcon,
  shop_branding: StoreIcon,
  pricing_or_source: Settings2Icon,
  catalog: PackageIcon,
  activate: RocketIcon,
}

export function SetupChecklist() {
  const { user, activeBotId } = useAdminSession()
  const scopeKey = `${user.id}:${activeBotId ?? "none"}`

  return <ScopedSetupChecklist key={scopeKey} botId={activeBotId} />
}

function ScopedSetupChecklist({ botId }: { botId: number | null }) {
  const router = useRouter()
  const { t } = useLocale()
  const { refreshSession } = useAdminSession()

  const [config, setConfig] = useState<BotConfigResponse | null>(null)
  const [loading, setLoading] = useState(botId !== null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const [activating, setActivating] = useState(false)
  const [activateError, setActivateError] = useState<string | null>(null)

  useEffect(() => {
    if (botId === null) return

    const controller = new AbortController()
    async function load() {
      try {
        const next = await adminRequestForBot<BotConfigResponse>(botId, `/bots/${botId}/config`, {
          signal: controller.signal,
        })
        if (controller.signal.aborted) return
        setConfig(next)
        setLoadError(null)
        setLoading(false)
      } catch (error) {
        if (controller.signal.aborted) return
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
          return
        }
        setLoadError(adminErrorText(error, t))
        setLoading(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [botId, refreshTick, router, t])

  function retryLoad() {
    if (botId === null) return
    setLoading(true)
    setLoadError(null)
    setRefreshTick((tick) => tick + 1)
  }

  async function handleActivate() {
    if (botId === null || activating) return
    setActivating(true)
    setActivateError(null)
    try {
      const updated = await adminRequestForBot<BotConfigResponse>(
        botId,
        `/bots/${botId}/activate`,
        { method: "POST" },
      )
      setConfig(updated)
      await refreshSession()
      toast.success(t("setup.activatedToast"))
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 401) {
        router.replace("/login")
        return
      }
      const message = adminErrorText(error, t)
      setActivateError(message)
      toast.error(message)
    } finally {
      setActivating(false)
    }
  }

  if (botId === null) {
    return (
      <div className="flex flex-col gap-6 px-4 py-4 md:py-6 lg:px-6">
        <Card>
          <CardHeader>
            <div className="flex items-start gap-3">
              <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
                <ListChecksIcon className="size-5" />
              </div>
              <div className="flex flex-col gap-1">
                <h1 className="font-heading text-lg font-semibold tracking-tight text-foreground">
                  {t("setup.title")}
                </h1>
                <CardDescription>{t("setup.description")}</CardDescription>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <AdminNotice>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>{t("botConfig.noActiveBot")}</span>
                <Button size="sm" variant="outline" nativeButton={false} render={<Link href={botsPath} />}>
                  {t("bots.goToBots")}
                </Button>
              </div>
            </AdminNotice>
          </CardContent>
        </Card>
      </div>
    )
  }

  if (loading) {
    return (
      <div className="flex flex-col gap-6 px-4 py-4 md:py-6 lg:px-6">
        <Skeleton className="h-36 w-full rounded-xl" />
        <Skeleton className="h-28 w-full rounded-xl" />
        <Skeleton className="h-28 w-full rounded-xl" />
        <Skeleton className="h-28 w-full rounded-xl" />
      </div>
    )
  }

  if (loadError || !config) {
    return (
      <div className="flex flex-col gap-6 px-4 py-4 md:py-6 lg:px-6">
        <AdminNotice error>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{loadError || t("setup.loadFailed")}</span>
            <Button size="sm" variant="outline" onClick={retryLoad}>
              {t("setup.retry")}
            </Button>
          </div>
        </AdminNotice>
      </div>
    )
  }

  const { setup } = config
  const progressPercent =
    setup.total_steps > 0 ? Math.round((setup.completed_steps / setup.total_steps) * 100) : 0

  return (
    <div className="flex flex-col gap-6 px-4 py-4 md:py-6 lg:px-6">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex items-start gap-3">
              <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
                <ListChecksIcon className="size-5" />
              </div>
              <div className="flex flex-col gap-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="font-heading text-lg font-semibold tracking-tight text-foreground">
                    {t("setup.title")}
                  </h1>
                  <Badge variant="outline">
                    {config.name}
                    {config.telegram_username
                      ? ` (@${config.telegram_username})`
                      : ` · ${config.slug}`}
                  </Badge>
                  <Badge variant={statusBadgeVariant(config.status)}>
                    {t(statusTranslationKey(config.status))}
                  </Badge>
                </div>
                <CardDescription>{t("setup.description")}</CardDescription>
              </div>
            </div>
          </div>
        </CardHeader>

        <CardContent className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="font-medium text-foreground">
              {t("setup.progressSummary", {
                completed: setup.completed_steps,
                total: setup.total_steps,
              })}
            </span>
            <span className="text-muted-foreground">
              {t("setup.requiredSummary", {
                completed: setup.required_completed,
                total: setup.required_total,
              })}
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary transition-all duration-300"
              style={{ width: `${progressPercent}%` }}
            />
          </div>
        </CardContent>
      </Card>

      {activateError ? <AdminNotice error>{activateError}</AdminNotice> : null}

      <div className="flex flex-col gap-3">
        {setup.steps.map((step) => {
          const Icon = STEP_ICON[step.key]
          return (
            <Card
              key={step.key}
              data-step-key={step.key}
              data-completed={String(step.completed)}
              className={cn(
                "transition-colors",
                step.completed ? "border-emerald-500/30" : undefined,
              )}
            >
              <CardContent className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
                <div className="flex items-start gap-3">
                  <div
                    className={cn(
                      "mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg border",
                      step.completed
                        ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                        : "bg-muted/60 text-muted-foreground",
                    )}
                  >
                    <Icon className="size-4.5" />
                  </div>
                  <div className="flex flex-col gap-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-foreground">
                        {t(`setup.step.${step.key}.title` as MessageKey)}
                      </span>
                      <Badge variant={step.required ? "secondary" : "outline"}>
                        {t(step.required ? "setup.requiredBadge" : "setup.recommendedBadge")}
                      </Badge>
                      <Badge
                        variant={step.completed ? "default" : "outline"}
                        className="gap-1"
                      >
                        {step.completed ? (
                          <CheckCircle2Icon className="size-3" />
                        ) : (
                          <CircleIcon className="size-3" />
                        )}
                        {t(step.completed ? "setup.completedBadge" : "setup.pendingBadge")}
                      </Badge>
                    </div>
                    <p className="text-sm text-muted-foreground">
                      {t(`setup.step.${step.key}.description` as MessageKey)}
                    </p>
                  </div>
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {step.key === "bot_token" ? (
                    <Button variant="outline" size="sm" nativeButton={false} render={<Link href={botSourcePath} />}>
                      {t("setup.step.bot_token.action")}
                      <ArrowRightIcon className="size-3.5" />
                    </Button>
                  ) : null}

                  {step.key === "shop_branding" ? (
                    <Button variant="outline" size="sm" nativeButton={false} render={<Link href={shopContentPath} />}>
                      {t("setup.step.shop_branding.action")}
                      <ArrowRightIcon className="size-3.5" />
                    </Button>
                  ) : null}

                  {step.key === "shop_branding" ? (
                    <Button variant="ghost" size="sm" nativeButton={false} render={<Link href={menuPath} />}>
                      {t("nav.menu")} ({t("common.optional")})
                    </Button>
                  ) : null}

                  {step.key === "pricing_or_source" ? (
                    <Button variant="outline" size="sm" nativeButton={false} render={<Link href={botSourcePath} />}>
                      {t("setup.step.pricing_or_source.action")}
                      <ArrowRightIcon className="size-3.5" />
                    </Button>
                  ) : null}

                  {step.key === "catalog" ? (
                    <>
                      <Button variant="outline" size="sm" nativeButton={false} render={<Link href={categoryPath} />}>
                        {t("setup.step.catalog.categoriesAction")}
                      </Button>
                      <Button variant="outline" size="sm" nativeButton={false} render={<Link href={productPath} />}>
                        {t("setup.step.catalog.productsAction")}
                      </Button>
                    </>
                  ) : null}

                  {step.key === "activate" ? (
                    <Button
                      size="sm"
                      disabled={!setup.can_activate || setup.is_active || activating}
                      onClick={() => void handleActivate()}
                    >
                      <RocketIcon className="size-3.5" />
                      {activating
                        ? t("setup.step.activate.activating")
                        : setup.is_active
                          ? t("setup.step.activate.alreadyActive")
                          : t("setup.step.activate.action")}
                    </Button>
                  ) : null}
                </div>
              </CardContent>
            </Card>
          )
        })}
      </div>
    </div>
  )
}

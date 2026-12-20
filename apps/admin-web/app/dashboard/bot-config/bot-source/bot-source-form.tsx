"use client"

import { useState, type ComponentType } from "react"
import {
  BellRingIcon,
  BotIcon,
  CableIcon,
  CheckIcon,
  CircleHelpIcon,
  EyeIcon,
  EyeOffIcon,
  FolderTreeIcon,
  KeyRoundIcon,
  Link2Icon,
  Loader2Icon,
  MegaphoneIcon,
  PackageCheckIcon,
  PlugZapIcon,
  RadioIcon,
  RefreshCwIcon,
  ShieldAlertIcon,
  ShoppingBagIcon,
  Trash2Icon,
  UserCheckIcon,
} from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useCurrency } from "@/components/currency-provider"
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
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import type {
  SupplierProviderType,
  SupplierSourceItem,
  SupplierSourceStatus,
} from "@/lib/admin-api"
import { localeTag, type MessageKey } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

import {
  calculateResellerPrice,
  type BaseCurrencyMode,
  useBotConfig,
} from "../bot-config-store"
import { CategoryGroupingSheet } from "./category-grouping-sheet"
import { ConnectSourceSheet } from "./connect-source-sheet"

type ToggleOptionKey =
  | "syncSourceNotifications"
  | "requireChannelJoin"
  | "restockNotifications"
  | "broadcastMirroring"
  | "ownerOrderAlerts"
  | "showApiKeyButton"

const NOTIFICATION_OPTIONS: Array<{
  key: ToggleOptionKey
  id: string
  titleKey: MessageKey
  descriptionKey: MessageKey
  icon: ComponentType<{ className?: string }>
}> = [
  {
    key: "syncSourceNotifications",
    id: "opt-sync-source-notifications",
    titleKey: "botSource.option.syncTitle",
    descriptionKey: "botSource.option.syncDescription",
    icon: BellRingIcon,
  },
  {
    key: "requireChannelJoin",
    id: "opt-require-channel-join",
    titleKey: "botSource.option.joinTitle",
    descriptionKey: "botSource.option.joinDescription",
    icon: UserCheckIcon,
  },
  {
    key: "restockNotifications",
    id: "opt-restock-notifications",
    titleKey: "botSource.option.restockTitle",
    descriptionKey: "botSource.option.restockDescription",
    icon: PackageCheckIcon,
  },
  {
    key: "broadcastMirroring",
    id: "opt-broadcast-mirroring",
    titleKey: "botSource.option.broadcastTitle",
    descriptionKey: "botSource.option.broadcastDescription",
    icon: MegaphoneIcon,
  },
  {
    key: "ownerOrderAlerts",
    id: "opt-owner-order-alerts",
    titleKey: "botSource.option.ownerOrdersTitle",
    descriptionKey: "botSource.option.ownerOrdersDescription",
    icon: ShoppingBagIcon,
  },
  {
    key: "showApiKeyButton",
    id: "opt-show-api-key-button",
    titleKey: "botSource.option.apiKeyTitle",
    descriptionKey: "botSource.option.apiKeyDescription",
    icon: KeyRoundIcon,
  },
]

const CURRENCY_OPTIONS: Array<{
  value: BaseCurrencyMode
  id: string
  titleKey: MessageKey
  descriptionKey: MessageKey
}> = [
  {
    value: "locale_default",
    id: "currency-locale-default",
    titleKey: "botSource.currency.defaultTitle",
    descriptionKey: "botSource.currency.defaultDescription",
  },
  {
    value: "usd_only",
    id: "currency-usd-only",
    titleKey: "botSource.currency.usdTitle",
    descriptionKey: "botSource.currency.usdDescription",
  },
]

const SOURCE_STATUS_META: Record<
  SupplierSourceStatus,
  { dotClass: string; labelKey: MessageKey }
> = {
  connected: { dotClass: "bg-emerald-500", labelKey: "botSource.connected" },
  paused: { dotClass: "bg-amber-500", labelKey: "botSource.statusPaused" },
  error: { dotClass: "bg-destructive", labelKey: "botSource.statusError" },
}

const PROVIDER_LABEL_KEYS: Record<SupplierProviderType, MessageKey> = {
  auto: "botSource.providerAuto",
  canboso_v2: "botSource.providerCanboso",
  internal_source_v1: "botSource.providerInternalSource",
  generic_rest: "botSource.providerGeneric",
}

function HelpTooltip({ text, label }: { text: string; label: string }) {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <button
            type="button"
            aria-label={label}
            className="inline-flex size-4 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        }
      >
        <CircleHelpIcon className="size-3.5" />
      </TooltipTrigger>
      <TooltipContent>{text}</TooltipContent>
    </Tooltip>
  )
}

export function BotSourceForm() {
  const { locale, t } = useLocale()
  const { formatPrice } = useCurrency()
  const {
    botId,
    hasToken,
    tokenMasked,
    isVerified,
    telegramUsername,
    sources,
    state,
    loading,
    loadError,
    saving,
    testingSourceId,
    syncingSourceId,
    reload,
    updateField,
    addSource,
    removeSource,
    testSource,
    syncSource,
    saveConfig,
  } = useBotConfig()
  const [showToken, setShowToken] = useState(false)
  const [connectOpen, setConnectOpen] = useState(false)
  const [groupingSourceId, setGroupingSourceId] = useState<number | null>(null)
  const [groupingOpenTick, setGroupingOpenTick] = useState(0)
  const [sourceToDisconnect, setSourceToDisconnect] = useState<SupplierSourceItem | null>(null)
  const groupingSource = sources.find((src) => src.id === groupingSourceId) ?? null

  if (botId === null) {
    return null
  }

  if (loading) {
    return (
      <div className="flex flex-col gap-6">
        <Skeleton className="h-64 w-full rounded-xl" />
        <Skeleton className="h-44 w-full rounded-xl" />
        <Skeleton className="h-72 w-full rounded-xl" />
      </div>
    )
  }

  if (loadError) {
    return (
      <AdminNotice error>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span>{loadError || t("botConfig.loadFailed")}</span>
          <Button size="sm" variant="outline" onClick={() => void reload()}>
            {t("botConfig.retry")}
          </Button>
        </div>
      </AdminNotice>
    )
  }

  const sampleSourcePrice = 100_000
  const previewSellingPrice = calculateResellerPrice(sampleSourcePrice, state.markupPercent)

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader className="border-b">
          <div className="flex items-start gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <BotIcon className="size-4.5" />
            </div>
            <div className="flex flex-col gap-0.5">
              <CardTitle>{t("botSource.connectionTitle")}</CardTitle>
              <CardDescription>{t("botSource.connectionDescription")}</CardDescription>
            </div>
          </div>
        </CardHeader>

        <CardContent>
          <FieldGroup>
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              <Field>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <FieldLabel htmlFor="bot-token">BOT_TOKEN</FieldLabel>
                    <HelpTooltip
                      label={t("botSource.botToken") + " " + t("common.help")}
                      text={t("botSource.botTokenHelp")}
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {hasToken && tokenMasked ? (
                      <Badge variant="outline" className="font-mono text-xs">
                        {tokenMasked}
                      </Badge>
                    ) : null}
                    {hasToken && isVerified ? (
                      <Badge variant="secondary">
                        {telegramUsername ? `@${telegramUsername}` : t("botConfig.statusVerified")}
                      </Badge>
                    ) : (
                      <Badge variant="secondary">{t("common.required")}</Badge>
                    )}
                  </div>
                </div>
                <div className="relative">
                  <Input
                    id="bot-token"
                    type={showToken ? "text" : "password"}
                    placeholder={
                      hasToken
                        ? t("botSource.keepExistingTokenPlaceholder")
                        : t("botSource.enterBotToken")
                    }
                    value={state.pendingBotToken}
                    onChange={(event) => updateField("pendingBotToken", event.target.value)}
                    className="pr-9"
                    autoComplete="off"
                  />
                  <button
                    type="button"
                    aria-label={t(showToken ? "common.hide" : "common.show") + " BOT_TOKEN"}
                    onClick={() => setShowToken((prev) => !prev)}
                    className="absolute inset-y-0 right-0 flex items-center px-2.5 text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none"
                  >
                    {showToken ? (
                      <EyeOffIcon className="size-4" />
                    ) : (
                      <EyeIcon className="size-4" />
                    )}
                  </button>
                </div>
                {hasToken ? (
                  <FieldDescription>{t("botSource.savedTokenHint")}</FieldDescription>
                ) : null}
              </Field>

              <Field>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <FieldLabel htmlFor="owner-telegram-id">OWNER_TELEGRAM_USER_ID</FieldLabel>
                    <HelpTooltip
                      label={"OWNER_TELEGRAM_USER_ID " + t("common.help")}
                      text={t("botSource.ownerIdHelp")}
                    />
                  </div>
                  <Badge variant="outline">{t("common.optional")}</Badge>
                </div>
                <Input
                  id="owner-telegram-id"
                  inputMode="numeric"
                  placeholder={t("botSource.exampleOwnerId")}
                  value={state.ownerTelegramUserId}
                  onChange={(event) => updateField("ownerTelegramUserId", event.target.value)}
                />
              </Field>
            </div>

            <Field className="max-w-md">
              <div className="flex items-center justify-between gap-2">
                <FieldLabel htmlFor="markup-percent">{t("botSource.markup")}</FieldLabel>
                <Badge variant="outline">{t("botSource.autoPricing")}</Badge>
              </div>
              <div className="relative">
                <Input
                  id="markup-percent"
                  type="number"
                  min={0}
                  max={1000}
                  step={1}
                  placeholder={t("botSource.exampleMarkup")}
                  className="pr-8"
                  value={state.markupPercent}
                  onChange={(event) => updateField("markupPercent", event.target.value)}
                />
                <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm text-muted-foreground">
                  %
                </span>
              </div>
              <FieldDescription>{t("botSource.markupDescription")}</FieldDescription>
              <div>
                <Badge variant="secondary" className="font-normal">
                  {t("botSource.preview", {
                    source: formatPrice(sampleSourcePrice),
                    selling: formatPrice(previewSellingPrice),
                  })}
                </Badge>
              </div>
            </Field>
          </FieldGroup>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="border-b">
          <div className="flex items-start gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <CableIcon className="size-4.5" />
            </div>
            <div className="flex flex-col gap-0.5">
              <CardTitle>{t("botSource.connectedSourcesTitle")}</CardTitle>
              <CardDescription>{t("botSource.connectedSourcesDescription")}</CardDescription>
            </div>
          </div>
          <CardAction>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setConnectOpen(true)}
            >
              <Link2Icon />
              {t("botSource.connect")}
            </Button>
          </CardAction>
        </CardHeader>

        <CardContent className="flex flex-col gap-4">
          <div className="flex items-center justify-between gap-4 rounded-lg border px-4 py-3.5">
            <div className="flex items-start gap-3">
              <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-md border bg-muted/50 text-muted-foreground">
                <RefreshCwIcon className="size-4" />
              </div>
              <div className="flex flex-col gap-0.5">
                <Label htmlFor="opt-auto-sync-catalog" className="cursor-pointer leading-snug">
                  {t("botSource.option.autoSyncTitle")}
                </Label>
                <p className="text-xs leading-relaxed text-muted-foreground">
                  {t("botSource.option.autoSyncDescription")}
                </p>
              </div>
            </div>
            <Switch
              id="opt-auto-sync-catalog"
              checked={state.autoSyncCatalog}
              onCheckedChange={(checked) => updateField("autoSyncCatalog", checked)}
            />
          </div>

          {sources.length === 0 ? (
            <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
              {t("botSource.noSources")}
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              {sources.map((source) => {
                const statusMeta = SOURCE_STATUS_META[source.status] ?? SOURCE_STATUS_META.connected
                const providerLabel = t(
                  PROVIDER_LABEL_KEYS[source.provider_type] ?? "botSource.providerGeneric",
                )
                const syncedLabel = source.last_synced_at
                  ? new Date(source.last_synced_at).toLocaleString(localeTag(locale))
                  : t("botSource.neverSynced")
                const supportsLiveSync = source.provider_type !== "generic_rest"
                const groupingRulesCount = source.category_rules?.rules.length ?? 0
                const isTesting = testingSourceId === source.id
                const isSyncing = syncingSourceId === source.id
                const isSourceBusy = isTesting || isSyncing

                return (
                  <div
                    key={source.id}
                    className="flex flex-col justify-between gap-4 rounded-lg border p-4 sm:flex-row sm:items-center"
                  >
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium text-foreground">{source.name}</span>
                        <Badge variant="outline" className="gap-1.5">
                          <span
                            className={cn("size-1.5 rounded-full", statusMeta.dotClass)}
                            aria-hidden="true"
                          />
                          {t(statusMeta.labelKey)}
                        </Badge>
                        <Badge variant="secondary">{providerLabel}</Badge>
                        {groupingRulesCount > 0 ? (
                          <Badge variant="outline">
                            {t("botSource.groupingRulesCount", { count: groupingRulesCount })}
                          </Badge>
                        ) : null}
                      </div>
                      <p className="truncate text-xs text-muted-foreground">{source.api_url}</p>
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                        <span>
                          {t("botSource.apiKeyLabel")}{" "}
                          <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px] text-foreground">
                            {source.api_key_masked}
                          </code>
                        </span>
                        <span>
                          {t("botSource.balance")}{" "}
                          <strong className="font-medium text-foreground">
                            {formatPrice(source.balance_vnd)}
                          </strong>
                        </span>
                        <span>{t("botSource.items", { count: source.catalog_count })}</span>
                        <span>
                          {t("botSource.lastSynced")} {syncedLabel}
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-wrap shrink-0 items-center gap-2">
                      {supportsLiveSync ? (
                        <>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={isSourceBusy}
                            onClick={() => void testSource(source.id)}
                          >
                            {isTesting ? (
                              <Loader2Icon className="animate-spin" aria-hidden="true" />
                            ) : (
                              <PlugZapIcon aria-hidden="true" />
                            )}
                            {isTesting ? t("botSource.testing") : t("botSource.testConnection")}
                          </Button>

                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={isSourceBusy}
                            onClick={() => void syncSource(source.id)}
                          >
                            <RefreshCwIcon
                              className={cn(isSyncing && "animate-spin")}
                              aria-hidden="true"
                            />
                            {isSyncing ? t("botSource.syncing") : t("botSource.sync")}
                          </Button>

                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={isSourceBusy}
                            onClick={() => {
                              setGroupingSourceId(source.id)
                              setGroupingOpenTick((tick) => tick + 1)
                            }}
                          >
                            <FolderTreeIcon aria-hidden="true" />
                            {t("botSource.categoryGrouping")}
                          </Button>
                        </>
                      ) : (
                        <Tooltip>
                          <TooltipTrigger
                            render={
                              <span tabIndex={0} className="inline-flex">
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled
                                  aria-label={`${t("botSource.sync")} — ${t("botSource.syncUnsupportedNote")}`}
                                >
                                  <RefreshCwIcon aria-hidden="true" />
                                  {t("botSource.sync")}
                                </Button>
                              </span>
                            }
                          />
                          <TooltipContent>{t("botSource.syncUnsupportedNote")}</TooltipContent>
                        </Tooltip>
                      )}

                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={isSourceBusy}
                        className="border-destructive/30 text-destructive hover:bg-destructive/10 hover:text-destructive"
                        onClick={() => setSourceToDisconnect(source)}
                      >
                        <Trash2Icon aria-hidden="true" />
                        {t("botSource.disconnect")}
                      </Button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="border-b">
          <div className="flex items-start gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <RadioIcon className="size-4.5" />
            </div>
            <div className="flex flex-col gap-0.5">
              <CardTitle>{t("botSource.channelNotificationsTitle")}</CardTitle>
              <CardDescription>{t("botSource.channelNotificationsDescription")}</CardDescription>
            </div>
          </div>
        </CardHeader>

        <CardContent className="flex flex-col gap-6">
          <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-sm text-amber-900 dark:text-amber-200">
            <ShieldAlertIcon className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <span>
              <strong>{t("botSource.important")}</strong>{" "}
              {t("botSource.botAdminRequirement")}
            </span>
          </div>

          <FieldGroup>
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              <Field>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <FieldLabel htmlFor="channel-link">{t("botSource.channelLink")}</FieldLabel>
                    <HelpTooltip
                      label={t("botSource.channelLink") + " " + t("common.help")}
                      text={t("botSource.channelLinkHelp")}
                    />
                  </div>
                  <Badge variant="outline">{t("botSource.channelGroup")}</Badge>
                </div>
                <Input
                  id="channel-link"
                  placeholder={t("botSource.channelExample")}
                  value={state.channelLink}
                  onChange={(event) => updateField("channelLink", event.target.value)}
                />
              </Field>

              <Field>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <FieldLabel htmlFor="topic-id">{t("botSource.topicId")}</FieldLabel>
                    <HelpTooltip
                      label={t("botSource.topicId") + " " + t("common.help")}
                      text={t("botSource.topicIdHelp")}
                    />
                  </div>
                  <Badge variant="outline">{t("common.optional")}</Badge>
                </div>
                <Input
                  id="topic-id"
                  placeholder={t("botSource.topicExample")}
                  value={state.topicId}
                  onChange={(event) => updateField("topicId", event.target.value)}
                />
              </Field>
            </div>

            <Field>
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <FieldLabel htmlFor="chat-id">{t("botSource.chatId")}</FieldLabel>
                  <HelpTooltip
                    label={t("botSource.chatId") + " " + t("common.help")}
                    text={t("botSource.chatIdHelp")}
                  />
                </div>
                <Badge variant="outline">{t("common.optional")}</Badge>
              </div>
              <Input
                id="chat-id"
                placeholder={t("botSource.chatIdExample")}
                value={state.chatIdOrUsername}
                onChange={(event) => updateField("chatIdOrUsername", event.target.value)}
              />
            </Field>
          </FieldGroup>

          <div className="space-y-2">
            <div className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
              {t("botSource.notificationOptions")}
            </div>
            <div className="divide-y rounded-lg border">
              {NOTIFICATION_OPTIONS.map((option) => {
                const Icon = option.icon
                return (
                  <div
                    key={option.key}
                    className="flex items-center justify-between gap-4 px-4 py-3.5"
                  >
                    <div className="flex items-start gap-3">
                      <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-md border bg-muted/50 text-muted-foreground">
                        <Icon className="size-4" />
                      </div>
                      <div className="flex flex-col gap-0.5">
                        <Label htmlFor={option.id} className="cursor-pointer leading-snug">
                          {t(option.titleKey)}
                        </Label>
                        <p className="text-xs leading-relaxed text-muted-foreground">
                          {t(option.descriptionKey)}
                        </p>
                      </div>
                    </div>
                    <Switch
                      id={option.id}
                      checked={state[option.key]}
                      onCheckedChange={(checked) => updateField(option.key, checked)}
                    />
                  </div>
                )
              })}
            </div>
          </div>

          <Separator />

          <div className="space-y-3">
            <div className="flex flex-col gap-0.5">
              <Label className="text-sm font-medium">{t("botSource.baseCurrency")}</Label>
              <p className="text-sm text-muted-foreground">
                {t("botSource.baseCurrencyDescription")}
              </p>
            </div>
            <RadioGroup
              value={state.baseCurrency}
              onValueChange={(value) => updateField("baseCurrency", value as BaseCurrencyMode)}
              className="grid grid-cols-1 gap-3 md:grid-cols-2"
            >
              {CURRENCY_OPTIONS.map((option) => {
                const isSelected = state.baseCurrency === option.value
                return (
                  <label
                    key={option.value}
                    htmlFor={option.id}
                    data-checked={isSelected ? "" : undefined}
                    className={cn(
                      "flex cursor-pointer items-start gap-3 rounded-lg border p-3.5 transition-colors",
                      isSelected
                        ? "border-primary bg-primary/5"
                        : "border-border hover:bg-muted/40",
                    )}
                  >
                    <RadioGroupItem id={option.id} value={option.value} className="mt-0.5" />
                    <div className="flex flex-col gap-1">
                      <span className="text-sm font-medium leading-none text-foreground">
                        {t(option.titleKey)}
                      </span>
                      <span className="text-xs leading-relaxed text-muted-foreground">
                        {t(option.descriptionKey)}
                      </span>
                    </div>
                  </label>
                )
              })}
            </RadioGroup>
          </div>
        </CardContent>

        <CardFooter className="flex flex-wrap items-center justify-between gap-3 border-t">
          <p className="text-xs text-muted-foreground">{t("botSource.rememberToSave")}</p>
          <Button type="button" disabled={saving} onClick={() => void saveConfig()}>
            <CheckIcon />
            {saving ? t("common.saving") : t("botSource.saveChanges")}
          </Button>
        </CardFooter>
      </Card>

      <ConnectSourceSheet
        open={connectOpen}
        onClose={() => setConnectOpen(false)}
        onAdd={addSource}
      />

      <CategoryGroupingSheet
        key={groupingSource ? `${groupingSource.id}:${groupingOpenTick}` : "closed"}
        open={groupingSource !== null}
        source={groupingSource}
        onClose={() => setGroupingSourceId(null)}
      />

      <AlertDialog
        open={sourceToDisconnect !== null}
        onOpenChange={(open) => {
          if (!open) setSourceToDisconnect(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("botSource.disconnectTitle")}</AlertDialogTitle>
            <AlertDialogDescription>
              {t("botSource.disconnectDescription", {
                name: sourceToDisconnect?.name ?? t("botSource.supplierSource"),
              })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                if (sourceToDisconnect) {
                  void removeSource(sourceToDisconnect.id)
                  setSourceToDisconnect(null)
                }
              }}
            >
              {t("botSource.disconnect")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

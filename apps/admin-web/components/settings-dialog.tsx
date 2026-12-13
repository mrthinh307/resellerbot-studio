"use client"

import {
  AlertCircleIcon,
  ChevronDownIcon,
  CheckIcon,
  MoonIcon,
  RefreshCwIcon,
  SearchIcon,
  Settings2Icon,
  SunIcon,
} from "lucide-react"
import { useTheme } from "next-themes"
import { useState } from "react"

import { useCurrency } from "@/components/currency-provider"
import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { formatExchangeRate, formatMoney } from "@/lib/currency"
import { localeTag } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

function SelectionCheck({ selected }: { selected: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "flex size-5 shrink-0 items-center justify-center rounded-full border transition-colors",
        selected
          ? "border-primary bg-primary text-primary-foreground"
          : "border-border bg-background/80"
      )}
    >
      {selected ? <CheckIcon className="size-3 stroke-[2.5]" /> : null}
    </span>
  )
}

function ThemePreview({ variant }: { variant: "light" | "dark" }) {
  const isLight = variant === "light"
  return (
    <div
      aria-hidden="true"
      className={cn(
        "flex h-24 w-full overflow-hidden rounded-lg border p-2 gap-2",
        isLight
          ? "border-zinc-200 bg-zinc-50"
          : "border-zinc-800 bg-zinc-950"
      )}
    >
      <div
        className={cn(
          "flex w-11 shrink-0 flex-col gap-1.5 rounded-md border p-1.5",
          isLight
            ? "border-zinc-200/80 bg-white"
            : "border-zinc-800/80 bg-zinc-900"
        )}
      >
        <div className="h-2 w-5 rounded-sm bg-blue-500/80" />
        <div
          className={cn(
            "mt-0.5 h-1.5 w-full rounded-sm",
            isLight ? "bg-zinc-200" : "bg-zinc-700"
          )}
        />
        <div
          className={cn(
            "h-1.5 w-4/5 rounded-sm",
            isLight ? "bg-zinc-200/80" : "bg-zinc-800"
          )}
        />
        <div
          className={cn(
            "h-1.5 w-3/4 rounded-sm",
            isLight ? "bg-zinc-200/80" : "bg-zinc-800"
          )}
        />
      </div>

      <div className="flex flex-1 flex-col gap-1.5">
        <div className="flex items-center justify-between">
          <div
            className={cn(
              "h-2 w-14 rounded-sm",
              isLight ? "bg-zinc-300" : "bg-zinc-700"
            )}
          />
          <div className="flex items-center gap-1">
            <span
              className={cn(
                "size-1.5 rounded-full",
                isLight ? "bg-zinc-300" : "bg-zinc-700"
              )}
            />
            <span
              className={cn(
                "size-1.5 rounded-full",
                isLight ? "bg-zinc-300" : "bg-zinc-700"
              )}
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          <div
            className={cn(
              "flex flex-col gap-1 rounded-md border p-1.5",
              isLight
                ? "border-zinc-200/80 bg-white"
                : "border-zinc-800/80 bg-zinc-900"
            )}
          >
            <div
              className={cn(
                "h-1 w-6 rounded-sm",
                isLight ? "bg-zinc-300" : "bg-zinc-700"
              )}
            />
            <div
              className={cn(
                "h-2 w-10 rounded-sm",
                isLight ? "bg-zinc-800" : "bg-zinc-100"
              )}
            />
          </div>
          <div
            className={cn(
              "flex flex-col gap-1 rounded-md border p-1.5",
              isLight
                ? "border-zinc-200/80 bg-white"
                : "border-zinc-800/80 bg-zinc-900"
            )}
          >
            <div
              className={cn(
                "h-1 w-7 rounded-sm",
                isLight ? "bg-zinc-300" : "bg-zinc-700"
              )}
            />
            <div
              className={cn(
                "h-2 w-8 rounded-sm",
                isLight ? "bg-zinc-700" : "bg-zinc-300"
              )}
            />
          </div>
        </div>

        <div
          className={cn(
            "flex flex-1 items-end gap-1 rounded-md border px-1.5 py-1",
            isLight
              ? "border-zinc-200/80 bg-white"
              : "border-zinc-800/80 bg-zinc-900"
          )}
        >
          <span className={cn("h-2 flex-1 rounded-xs", isLight ? "bg-zinc-300" : "bg-zinc-700")} />
          <span className={cn("h-3.5 flex-1 rounded-xs", isLight ? "bg-zinc-400" : "bg-zinc-600")} />
          <span className={cn("h-2.5 flex-1 rounded-xs", isLight ? "bg-zinc-300" : "bg-zinc-700")} />
          <span className={cn("h-4 flex-1 rounded-xs", isLight ? "bg-zinc-700" : "bg-zinc-300")} />
          <span className={cn("h-3 flex-1 rounded-xs", isLight ? "bg-zinc-400" : "bg-zinc-600")} />
        </div>
      </div>
    </div>
  )
}

function formatUpdatedTime(isoString: string, locale: "vi" | "en"): string {
  const parsed = Date.parse(isoString)
  if (!Number.isFinite(parsed)) return isoString
  return new Date(parsed).toLocaleString(localeTag(locale), {
    hour: "2-digit",
    minute: "2-digit",
    day: "2-digit",
    month: "2-digit",
  })
}

const cardBaseClass =
  "group flex w-full cursor-pointer text-left transition-colors rounded-xl border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

function cardStateClass(selected: boolean): string {
  return selected
    ? "border-primary bg-primary/[0.04] ring-1 ring-primary"
    : "border-border bg-card/50 hover:border-foreground/25 hover:bg-muted/40"
}

export function SettingsDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { locale, setLocale, t } = useLocale()
  const { resolvedTheme, setTheme } = useTheme()
  const {
    currency,
    setCurrency,
    exchangeRate,
    rateStatus,
    isRefreshingRate,
    refreshRate,
  } = useCurrency()
  const [currencyPickerOpen, setCurrencyPickerOpen] = useState(false)
  const [currencySearch, setCurrencySearch] = useState("")

  const activeTheme = resolvedTheme === "light" ? "light" : "dark"

  const themeOptions = [
    {
      value: "light" as const,
      title: t("settings.themeLight"),
      description: t("settings.themeLightDescription"),
      icon: SunIcon,
    },
    {
      value: "dark" as const,
      title: t("settings.themeDark"),
      description: t("settings.themeDarkDescription"),
      icon: MoonIcon,
    },
  ]

  const languageOptions = [
    {
      value: "vi" as const,
      code: "VI",
      title: t("language.vietnamese"),
      subtitle: t("settings.languageViSubtitle"),
    },
    {
      value: "en" as const,
      code: "EN",
      title: t("language.english"),
      subtitle: t("settings.languageEnSubtitle"),
    },
  ]

  const currencyNames = new Intl.DisplayNames(localeTag(locale), { type: "currency" })
  const currencyOptions = Object.keys(
    exchangeRate?.rates ?? { VND: 1, USD: 1 }
  )
    .map((code) => ({
      value: code,
      name: currencyNames.of(code) ?? code,
    }))
    .sort((left, right) => {
      if (left.value === "VND") return -1
      if (right.value === "VND") return 1
      if (left.value === "USD") return -1
      if (right.value === "USD") return 1
      return left.name.localeCompare(right.name, localeTag(locale))
    })
  const normalizedCurrencySearch = currencySearch.trim().toLocaleLowerCase(localeTag(locale))
  const filteredCurrencyOptions = currencyOptions.filter(({ value, name }) =>
    `${value} ${name}`.toLocaleLowerCase(localeTag(locale)).includes(normalizedCurrencySearch)
  )
  const activeRate = exchangeRate?.rates[currency]
  const displayedRateCurrency = activeRate === undefined ? "VND" : currency

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="gap-0 overflow-hidden p-0 sm:max-w-2xl">
        <DialogHeader className="border-b px-6 py-5 pr-12 text-left">
          <DialogTitle className="flex items-center gap-2 text-lg font-semibold tracking-tight">
            <Settings2Icon className="size-4.5 text-muted-foreground" aria-hidden="true" />
            <span>{t("settings.title")}</span>
          </DialogTitle>
          <DialogDescription>{t("settings.description")}</DialogDescription>
        </DialogHeader>

        <div className="max-h-[min(72vh,640px)] space-y-6 overflow-y-auto px-6 py-6">
          <section aria-labelledby="settings-theme-heading" className="space-y-3">
            <div className="space-y-0.5">
              <h2
                id="settings-theme-heading"
                className="text-sm font-medium text-foreground"
              >
                {t("settings.themeTitle")}
              </h2>
              <p className="text-xs text-muted-foreground">
                {t("settings.themeDescription")}
              </p>
            </div>
            <div
              role="radiogroup"
              aria-label={t("settings.themeLabel")}
              className="grid grid-cols-1 gap-3 sm:grid-cols-2"
            >
              {themeOptions.map((option) => {
                const selected = activeTheme === option.value
                const Icon = option.icon
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    onClick={() => setTheme(option.value)}
                    className={cn(
                      cardBaseClass,
                      "flex-col gap-3 p-3",
                      cardStateClass(selected)
                    )}
                  >
                    <ThemePreview variant={option.value} />
                    <div className="flex w-full items-center justify-between gap-3 px-0.5">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <Icon
                          className="size-4 shrink-0 text-muted-foreground"
                          aria-hidden="true"
                        />
                        <div className="min-w-0">
                          <div className="text-sm font-medium leading-tight text-foreground">
                            {option.title}
                          </div>
                          <div className="truncate text-xs text-muted-foreground">
                            {option.description}
                          </div>
                        </div>
                      </div>
                      <SelectionCheck selected={selected} />
                    </div>
                  </button>
                )
              })}
            </div>
          </section>

          <section aria-labelledby="settings-language-heading" className="space-y-3">
            <div className="space-y-0.5">
              <h2
                id="settings-language-heading"
                className="text-sm font-medium text-foreground"
              >
                {t("settings.languageTitle")}
              </h2>
              <p className="text-xs text-muted-foreground">
                {t("settings.languageDescription")}
              </p>
            </div>
            <div
              role="radiogroup"
              aria-label={t("language.switch")}
              className="grid grid-cols-1 gap-3 sm:grid-cols-2"
            >
              {languageOptions.map((option) => {
                const selected = locale === option.value
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    onClick={() => setLocale(option.value)}
                    className={cn(
                      cardBaseClass,
                      "items-center justify-between gap-3 p-3.5",
                      cardStateClass(selected)
                    )}
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-xs font-semibold tracking-tight text-foreground">
                        {option.code}
                      </span>
                      <div className="min-w-0">
                        <div className="text-sm font-medium leading-tight text-foreground">
                          {option.title}
                        </div>
                        <div className="truncate text-xs text-muted-foreground">
                          {option.subtitle}
                        </div>
                      </div>
                    </div>
                    <SelectionCheck selected={selected} />
                  </button>
                )
              })}
            </div>
          </section>

          <section aria-labelledby="settings-currency-heading" className="space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="space-y-0.5">
                <h2
                  id="settings-currency-heading"
                  className="text-sm font-medium text-foreground"
                >
                  {t("settings.currencyTitle")}
                </h2>
                <p className="text-xs text-muted-foreground">
                  {t("settings.currencyDescription")}
                </p>
              </div>

              <div className="inline-flex items-center gap-1.5 rounded-md border bg-muted/40 px-2.5 py-1 text-xs tabular-nums">
                {rateStatus === "loading" && !exchangeRate ? (
                  <>
                    <span
                      className="size-1.5 animate-pulse rounded-full bg-muted-foreground"
                      aria-hidden="true"
                    />
                    <span className="text-muted-foreground">
                      {t("settings.rateLoading")}
                    </span>
                  </>
                ) : exchangeRate ? (
                  <>
                    <span
                      className={cn(
                        "size-1.5 rounded-full",
                        exchangeRate.stale ? "bg-amber-500" : "bg-emerald-500"
                      )}
                      aria-hidden="true"
                    />
                    <span className="font-medium text-foreground">
                      {t("settings.rateValue", {
                        rate: formatExchangeRate(
                          activeRate ?? exchangeRate.rates.VND,
                          displayedRateCurrency,
                          locale
                        ),
                      })}
                    </span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      aria-label={t("settings.refreshRate")}
                      disabled={isRefreshingRate}
                      onClick={() => void refreshRate(true)}
                    >
                      <RefreshCwIcon
                        className={cn("size-3.5", isRefreshingRate && "animate-spin")}
                        aria-hidden="true"
                      />
                    </Button>
                  </>
                ) : (
                  <>
                    <span
                      className="size-1.5 rounded-full bg-amber-500"
                      aria-hidden="true"
                    />
                    <span className="text-muted-foreground">{t("settings.rateStale")}</span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      aria-label={t("settings.refreshRate")}
                      disabled={isRefreshingRate}
                      onClick={() => void refreshRate(true)}
                    >
                      <RefreshCwIcon
                        className={cn("size-3.5", isRefreshingRate && "animate-spin")}
                        aria-hidden="true"
                      />
                    </Button>
                  </>
                )}
              </div>
            </div>

            <Popover
              open={currencyPickerOpen}
              onOpenChange={(open) => {
                setCurrencyPickerOpen(open)
                if (!open) setCurrencySearch("")
              }}
            >
              <PopoverTrigger
                render={
                  <Button
                    type="button"
                    variant="outline"
                    aria-label={t("settings.currencyLabel")}
                    aria-haspopup="listbox"
                    aria-expanded={currencyPickerOpen}
                    className="h-11 w-full justify-between px-3"
                  />
                }
              >
                <span className="flex min-w-0 items-center gap-3 text-left">
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-md border bg-muted/60 text-xs font-semibold">
                    {currency}
                  </span>
                  <span className="truncate text-sm">
                    {currencyOptions.find((option) => option.value === currency)?.name ??
                      currency}
                  </span>
                </span>
                <ChevronDownIcon className="size-4 text-muted-foreground" aria-hidden="true" />
              </PopoverTrigger>
              <PopoverContent
                align="start"
                className="w-[var(--anchor-width)] min-w-64 overflow-hidden p-2"
              >
                <div className="relative">
                  <SearchIcon
                    className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <Input
                    autoFocus
                    aria-label={t("settings.currencySearch")}
                    placeholder={t("settings.currencySearch")}
                    value={currencySearch}
                    onChange={(event) => setCurrencySearch(event.target.value)}
                    className="pl-8"
                  />
                </div>
                <div
                  role="listbox"
                  aria-label={t("settings.currencyLabel")}
                  className="mt-2 max-h-64 overflow-y-auto"
                >
                  {filteredCurrencyOptions.length > 0 ? (
                    filteredCurrencyOptions.map((option) => {
                      const selected = currency === option.value
                      return (
                        <button
                          key={option.value}
                          type="button"
                          role="option"
                          aria-selected={selected}
                          onClick={() => {
                            setCurrency(option.value)
                            setCurrencyPickerOpen(false)
                            setCurrencySearch("")
                          }}
                          className="flex w-full items-center justify-between gap-3 rounded-md px-2.5 py-2 text-left text-sm outline-none hover:bg-accent focus-visible:bg-accent"
                        >
                          <span className="flex min-w-0 items-center gap-3">
                            <span className="w-10 shrink-0 font-medium">{option.value}</span>
                            <span className="truncate text-muted-foreground">{option.name}</span>
                          </span>
                          {selected ? (
                            <CheckIcon className="size-4 shrink-0" aria-hidden="true" />
                          ) : null}
                        </button>
                      )
                    })
                  ) : (
                    <p className="px-2.5 py-6 text-center text-sm text-muted-foreground">
                      {t("settings.currencyNoResults")}
                    </p>
                  )}
                </div>
              </PopoverContent>
            </Popover>

            {exchangeRate ? (
              <div className="flex flex-wrap items-center justify-between gap-2 px-0.5 text-xs text-muted-foreground">
                <span>
                  {t("settings.rateSource", {
                    provider: exchangeRate.provider,
                    time: formatUpdatedTime(exchangeRate.updatedAt, locale),
                  })}
                </span>
                <span className="tabular-nums">
                  {t("settings.ratePreview", {
                    vnd: formatMoney(100_000, locale, "VND"),
                    usd: formatMoney(100_000, locale, currency, exchangeRate.rates),
                  })}
                </span>
              </div>
            ) : rateStatus === "error" ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-900 dark:text-amber-200">
                <div className="flex items-center gap-2">
                  <AlertCircleIcon
                    className="size-4 shrink-0 text-amber-600 dark:text-amber-400"
                    aria-hidden="true"
                  />
                  <span>{t("settings.rateUnavailable")}</span>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  disabled={isRefreshingRate}
                  onClick={() => void refreshRate(true)}
                >
                  {t("common.tryAgain")}
                </Button>
              </div>
            ) : null}
          </section>
        </div>
      </DialogContent>
    </Dialog>
  )
}

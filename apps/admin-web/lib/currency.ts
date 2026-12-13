import { localeTag, type Locale } from "@/lib/i18n/locale"

export const CURRENCY_COOKIE = "admin_currency"

export type Currency = string

export function resolveCurrency(value: string | undefined): Currency {
  const currency = value?.trim().toUpperCase()
  return currency && /^[A-Z]{3}$/.test(currency) ? currency : "VND"
}

export function formatMoney(
  amountVnd: number,
  locale: Locale,
  currency: Currency = "VND",
  rates?: Record<string, number> | null
): string {
  if (currency === "VND") {
    return `${new Intl.NumberFormat(localeTag(locale), {
      maximumFractionDigits: 0,
    }).format(amountVnd)} VND`
  }

  const vndPerUsd = rates?.VND
  const currencyPerUsd = rates?.[currency]
  if (
    typeof vndPerUsd !== "number" ||
    !Number.isFinite(vndPerUsd) ||
    vndPerUsd <= 0 ||
    typeof currencyPerUsd !== "number" ||
    !Number.isFinite(currencyPerUsd) ||
    currencyPerUsd <= 0
  ) {
    return `${new Intl.NumberFormat(localeTag(locale), {
      maximumFractionDigits: 0,
    }).format(amountVnd)} VND`
  }

  return formatCurrencyAmount(
    (amountVnd / vndPerUsd) * currencyPerUsd,
    locale,
    currency
  )
}

export function formatExchangeRate(
  ratePerUsd: number,
  currency: Currency,
  locale: Locale
): string {
  return formatCurrencyAmount(ratePerUsd, locale, currency)
}

function formatCurrencyAmount(
  amount: number,
  locale: Locale,
  currency: Currency
): string {
  if (currency === "VND") {
    return `${new Intl.NumberFormat(localeTag(locale), {
      maximumFractionDigits: 0,
    }).format(amount)} VND`
  }

  return new Intl.NumberFormat(localeTag(locale), {
    style: "currency",
    currency,
  }).format(amount)
}

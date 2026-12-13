import { cookies } from "next/headers"
import { Suspense, type ReactNode } from "react"

import { CURRENCY_COOKIE, resolveCurrency } from "@/lib/currency"
import { LOCALE_COOKIE, resolveLocale } from "@/lib/i18n/locale"

import { CurrencyProvider } from "./currency-provider"
import { LocaleProvider } from "./locale-provider"

async function RequestLocale({ children }: { children: ReactNode }) {
  const cookieStore = await cookies()
  const locale = resolveLocale(cookieStore.get(LOCALE_COOKIE)?.value)
  const currency = resolveCurrency(cookieStore.get(CURRENCY_COOKIE)?.value)
  return (
    <LocaleProvider initialLocale={locale}>
      <CurrencyProvider initialCurrency={currency}>{children}</CurrencyProvider>
    </LocaleProvider>
  )
}

export function RequestLocaleProvider({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <LocaleProvider initialLocale="vi">
          <CurrencyProvider initialCurrency="VND">{children}</CurrencyProvider>
        </LocaleProvider>
      }
    >
      <RequestLocale>{children}</RequestLocale>
    </Suspense>
  )
}

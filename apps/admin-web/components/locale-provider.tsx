"use client"

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react"

import {
  LOCALE_COOKIE,
  localeTag,
  translate,
  type Locale,
  type Translator,
} from "@/lib/i18n/locale"

type LocaleContextValue = {
  locale: Locale
  localeTag: string
  setLocale: (locale: Locale) => void
  t: Translator
}

const LocaleContext = createContext<LocaleContextValue | null>(null)

export function LocaleProvider({
  initialLocale,
  children,
}: {
  initialLocale: Locale
  children: ReactNode
}) {
  const [locale, setLocaleState] = useState(initialLocale)

  const setLocale = useCallback((nextLocale: Locale) => {
    const secure = window.location.protocol === "https:" ? "; Secure" : ""
    document.cookie = `${LOCALE_COOKIE}=${nextLocale}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`
    document.documentElement.lang = nextLocale
    setLocaleState(nextLocale)
  }, [])

  const t = useCallback<Translator>(
    (key, values) => translate(locale, key, values),
    [locale]
  )
  const value = useMemo(
    () => ({ locale, localeTag: localeTag(locale), setLocale, t }),
    [locale, setLocale, t]
  )

  useEffect(() => {
    document.documentElement.lang = locale
  }, [locale])

  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>
}

export function useLocale(): LocaleContextValue {
  const context = useContext(LocaleContext)
  if (!context) throw new Error("useLocale must be used within a LocaleProvider.")
  return context
}

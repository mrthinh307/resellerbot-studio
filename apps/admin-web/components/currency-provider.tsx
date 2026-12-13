"use client"

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react"

import { useLocale } from "@/components/locale-provider"
import {
  CURRENCY_COOKIE,
  formatMoney,
  type Currency,
} from "@/lib/currency"
import {
  EXCHANGE_RATE_STORAGE_KEY,
  EXCHANGE_RATE_TTL_MS,
  isValidExchangeRateData,
  type ExchangeRateData,
  type ExchangeRateStatus,
  type StoredExchangeRate,
} from "@/lib/exchange-rate"

type CurrencyContextValue = {
  currency: Currency
  setCurrency: (currency: Currency) => void
  formatPrice: (amountVnd: number) => string
  exchangeRate: ExchangeRateData | null
  rateStatus: ExchangeRateStatus
  isRefreshingRate: boolean
  refreshRate: (force?: boolean) => Promise<void>
}

const CurrencyContext = createContext<CurrencyContextValue | null>(null)

function readStoredExchangeRate(): StoredExchangeRate | null {
  try {
    const raw = window.localStorage.getItem(EXCHANGE_RATE_STORAGE_KEY)
    if (!raw) return null
    const parsed: unknown = JSON.parse(raw)
    if (
      typeof parsed === "object" &&
      parsed !== null &&
      "fetchedAt" in parsed &&
      typeof parsed.fetchedAt === "number" &&
      Number.isFinite(parsed.fetchedAt) &&
      isValidExchangeRateData(parsed)
    ) {
      return parsed as StoredExchangeRate
    }
    return null
  } catch {
    return null
  }
}

function writeStoredExchangeRate(data: ExchangeRateData): void {
  try {
    const payload: StoredExchangeRate = { ...data, fetchedAt: Date.now() }
    window.localStorage.setItem(EXCHANGE_RATE_STORAGE_KEY, JSON.stringify(payload))
  } catch {
    // Ignore storage quota or private browsing errors.
  }
}

export function CurrencyProvider({
  initialCurrency,
  children,
}: {
  initialCurrency: Currency
  children: ReactNode
}) {
  const { locale } = useLocale()
  const [currency, setCurrencyState] = useState<Currency>(initialCurrency)
  const [exchangeRate, setExchangeRate] = useState<ExchangeRateData | null>(null)
  const [rateStatus, setRateStatus] = useState<ExchangeRateStatus>("loading")
  const [isRefreshingRate, setIsRefreshingRate] = useState(false)

  const refreshingRef = useRef(false)
  const exchangeRateRef = useRef<ExchangeRateData | null>(null)

  useEffect(() => {
    exchangeRateRef.current = exchangeRate
  }, [exchangeRate])

  const fetchLiveRate = useCallback(async (force = false) => {
    if (refreshingRef.current) return
    refreshingRef.current = true
    setIsRefreshingRate(true)
    if (!exchangeRateRef.current) {
      setRateStatus("loading")
    }

    try {
      const response = await fetch(
        force ? "/api/exchange-rate?refresh=1" : "/api/exchange-rate",
        { cache: "no-store" }
      )
      if (!response.ok) {
        throw new Error(`Exchange rate API failed with ${response.status}`)
      }
      const payload: unknown = await response.json()
      if (!isValidExchangeRateData(payload)) {
        throw new Error("Invalid exchange rate payload")
      }
      exchangeRateRef.current = payload
      setExchangeRate(payload)
      setRateStatus("ready")
      writeStoredExchangeRate(payload)
    } catch {
      if (exchangeRateRef.current) {
        setExchangeRate((prev) => (prev ? { ...prev, stale: true } : prev))
        setRateStatus("ready")
      } else {
        setRateStatus("error")
      }
    } finally {
      refreshingRef.current = false
      setIsRefreshingRate(false)
    }
  }, [])

  useEffect(() => {
    const frameId = window.requestAnimationFrame(() => {
      const stored = readStoredExchangeRate()
      if (stored) {
        const initialData: ExchangeRateData = {
          rates: stored.rates,
          provider: stored.provider,
          updatedAt: stored.updatedAt,
          stale: stored.stale,
        }
        exchangeRateRef.current = initialData
        setExchangeRate(initialData)
        setRateStatus("ready")
        if (Date.now() - stored.fetchedAt >= EXCHANGE_RATE_TTL_MS) {
          void fetchLiveRate(false)
        }
        return
      }
      void fetchLiveRate(false)
    })
    return () => window.cancelAnimationFrame(frameId)
  }, [fetchLiveRate])

  const setCurrency = useCallback(
    (nextCurrency: Currency) => {
      const secure = window.location.protocol === "https:" ? "; Secure" : ""
      document.cookie = `${CURRENCY_COOKIE}=${nextCurrency}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`
      setCurrencyState(nextCurrency)
      if (nextCurrency !== "VND" && !exchangeRateRef.current && !refreshingRef.current) {
        void fetchLiveRate(false)
      }
    },
    [fetchLiveRate]
  )

  const activeCurrency =
    exchangeRate && !Object.hasOwn(exchangeRate.rates, currency) ? "VND" : currency

  useEffect(() => {
    if (exchangeRate && !Object.hasOwn(exchangeRate.rates, currency)) {
      const secure = window.location.protocol === "https:" ? "; Secure" : ""
      document.cookie = `${CURRENCY_COOKIE}=VND; Path=/; Max-Age=31536000; SameSite=Lax${secure}`
    }
  }, [currency, exchangeRate])

  const refreshRate = useCallback(
    (force = true) => fetchLiveRate(force),
    [fetchLiveRate]
  )

  const formatPrice = useCallback(
    (amountVnd: number) =>
      formatMoney(amountVnd, locale, activeCurrency, exchangeRate?.rates),
    [locale, activeCurrency, exchangeRate?.rates]
  )

  const value = useMemo(
    () => ({
      currency: activeCurrency,
      setCurrency,
      formatPrice,
      exchangeRate,
      rateStatus,
      isRefreshingRate,
      refreshRate,
    }),
    [
      activeCurrency,
      setCurrency,
      formatPrice,
      exchangeRate,
      rateStatus,
      isRefreshingRate,
      refreshRate,
    ]
  )

  return (
    <CurrencyContext.Provider value={value}>{children}</CurrencyContext.Provider>
  )
}

export function useCurrency(): CurrencyContextValue {
  const context = useContext(CurrencyContext)
  if (!context) {
    throw new Error("useCurrency must be used within a CurrencyProvider.")
  }
  return context
}

import {
  EXCHANGE_RATE_TTL_MS,
  type ExchangeRateData,
} from "@/lib/exchange-rate"

let cachedRate: ExchangeRateData | null = null
let cachedAt = 0

function isValidRateNumber(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isFinite(value) &&
    value > 0 &&
    value < 1_000_000_000_000
  )
}

function normalizeRates(value: unknown): Record<string, number> | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return null
  }

  const rates: Record<string, number> = {}
  for (const [rawCurrency, rawRate] of Object.entries(value)) {
    const currency = rawCurrency.toUpperCase()
    if (/^[A-Z]{3}$/.test(currency) && isValidRateNumber(rawRate)) {
      rates[currency] = rawRate
    }
  }
  return isValidRateNumber(rates.VND) && isValidRateNumber(rates.USD)
    ? rates
    : null
}

function toIsoDateOrNow(rawDate: unknown): string {
  if (typeof rawDate === "string" && rawDate.trim().length > 0) {
    const parsed = Date.parse(rawDate)
    if (Number.isFinite(parsed)) {
      return new Date(parsed).toISOString()
    }
  }
  return new Date().toISOString()
}

type RateProvider = {
  url: string
  parse: (payload: unknown) => ExchangeRateData | null
}

function toExchangeRateData(
  rawRates: unknown,
  provider: string,
  rawDate: unknown
): ExchangeRateData | null {
  const rates = normalizeRates(rawRates)
  if (!rates) return null
  return {
    rates,
    provider,
    updatedAt: toIsoDateOrNow(rawDate),
  }
}

const PROVIDERS: RateProvider[] = [
  {
    url: "https://open.er-api.com/v6/latest/USD",
    parse: (payload) => {
      if (typeof payload !== "object" || payload === null) return null
      const data = payload as {
        result?: unknown
        time_last_update_unix?: unknown
        rates?: unknown
      }
      if (data.result !== "success") return null
      const updatedAt =
        typeof data.time_last_update_unix === "number" &&
        Number.isFinite(data.time_last_update_unix)
          ? new Date(data.time_last_update_unix * 1000).toISOString()
          : undefined
      return toExchangeRateData(data.rates, "ExchangeRate-API", updatedAt)
    },
  },
  {
    url: "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json",
    parse: (payload) => {
      if (typeof payload !== "object" || payload === null) return null
      const data = payload as {
        date?: unknown
        usd?: unknown
      }
      return toExchangeRateData(data.usd, "Currency API (jsDelivr)", data.date)
    },
  },
  {
    url: "https://latest.currency-api.pages.dev/v1/currencies/usd.json",
    parse: (payload) => {
      if (typeof payload !== "object" || payload === null) return null
      const data = payload as {
        date?: unknown
        usd?: unknown
      }
      return toExchangeRateData(data.usd, "Currency API (Cloudflare)", data.date)
    },
  },
]

async function fetchFromProviders(
  forceRefresh: boolean
): Promise<ExchangeRateData | null> {
  const cacheBuster = forceRefresh ? Date.now().toString() : null

  for (const provider of PROVIDERS) {
    try {
      const url = new URL(provider.url)
      if (cacheBuster) {
        url.searchParams.set("_refresh", cacheBuster)
      }

      const response = await fetch(url, {
        cache: "no-store",
        headers: {
          "Cache-Control": "no-cache, no-store",
          Pragma: "no-cache",
        },
        signal: AbortSignal.timeout(5000),
      })
      if (!response.ok) continue
      const payload: unknown = await response.json()
      const parsed = provider.parse(payload)
      if (parsed) return parsed
    } catch {
      // Try next provider
    }
  }
  return null
}

export async function GET(request: Request) {
  const url = new URL(request.url)
  const forceRefresh = url.searchParams.get("refresh") === "1"

  if (
    !forceRefresh &&
    cachedRate !== null &&
    Date.now() - cachedAt < EXCHANGE_RATE_TTL_MS
  ) {
    return Response.json(cachedRate, {
      headers: { "Cache-Control": "no-store" },
    })
  }

  const freshRate = await fetchFromProviders(forceRefresh)
  if (freshRate) {
    cachedRate = freshRate
    cachedAt = Date.now()
    return Response.json(freshRate, {
      headers: { "Cache-Control": "no-store" },
    })
  }

  if (cachedRate) {
    return Response.json(
      { ...cachedRate, stale: true },
      { headers: { "Cache-Control": "no-store" } }
    )
  }

  return Response.json(
    { error: "exchange_rate_unavailable" },
    { status: 503, headers: { "Cache-Control": "no-store" } }
  )
}

export const EXCHANGE_RATE_STORAGE_KEY = "admin_exchange_rate_v2"
export const EXCHANGE_RATE_TTL_MS = 15 * 60 * 1000

export type ExchangeRateData = {
  rates: Record<string, number>
  provider: string
  updatedAt: string
  stale?: boolean
}

export type StoredExchangeRate = ExchangeRateData & {
  fetchedAt: number
}

export type ExchangeRateStatus = "loading" | "ready" | "error"

export function isValidExchangeRateData(value: unknown): value is ExchangeRateData {
  if (typeof value !== "object" || value === null) return false
  const record = value as Record<string, unknown>
  const rates = record.rates
  if (typeof rates !== "object" || rates === null || Array.isArray(rates)) {
    return false
  }

  const normalizedRates = rates as Record<string, unknown>
  const hasValidRates = Object.entries(normalizedRates).every(
    ([currency, rate]) =>
      /^[A-Z]{3}$/.test(currency) &&
      typeof rate === "number" &&
      Number.isFinite(rate) &&
      rate > 0 &&
      rate < 1_000_000_000_000
  )

  return (
    hasValidRates &&
    typeof normalizedRates.VND === "number" &&
    normalizedRates.VND > 1000 &&
    normalizedRates.VND < 1_000_000 &&
    typeof normalizedRates.USD === "number" &&
    normalizedRates.USD > 0 &&
    typeof record.provider === "string" &&
    record.provider.trim().length > 0 &&
    typeof record.updatedAt === "string" &&
    record.updatedAt.trim().length > 0 &&
    (record.stale === undefined || typeof record.stale === "boolean")
  )
}

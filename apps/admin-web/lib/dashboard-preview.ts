import { formatMoney, type Currency } from "@/lib/currency"
import type { Locale, MessageKey } from "@/lib/i18n/locale"

export const sources = ["all", "supplier", "own"] as const
export type Source = (typeof sources)[number]
export type OrderSource = Exclude<Source, "all">
export const sourceMessageKeys: Record<Source, MessageKey> = {
  all: "source.all",
  supplier: "source.supplierBot",
  own: "source.ownStock",
}
export type Order = {
  id: number
  date: string
  product: string
  source: OrderSource
  amount: number
  delivered: boolean
}

export const money = (
  value: number,
  locale: Locale,
  currency: Currency = "VND",
  rates?: Record<string, number> | null
) => formatMoney(value, locale, currency, rates)

// Fixed reporting date keeps the dashboard preview reproducible.
export const reportingDay = "2026-12-13"

export function dailyRevenue(orders: Order[], days: number, endDate = reportingDay) {
  const end = Date.parse(endDate)
  const rows = Array.from({ length: days }, (_, index) => ({
    date: new Date(end - (days - 1 - index) * 86400000).toISOString().slice(0, 10),
    supplier: 0,
    own: 0,
  }))
  const byDate = new Map(rows.map(row => [row.date, row]))
  for (const order of orders) {
    const row = byDate.get(order.date)
    if (row) row[order.source] += order.amount
  }
  return rows
}

export const daysThisMonth = new Date(reportingDay).getUTCDate()

export function totalRevenue(rows: ReturnType<typeof dailyRevenue>) {
  return rows.reduce((total, row) => total + row.supplier + row.own, 0)
}

const products = [
  { product: "Storage plan", source: "supplier", amount: 79000 },
  { product: "Design template pack", source: "own", amount: 149000 },
  { product: "Online course", source: "supplier", amount: 99000 },
  { product: "Setup service", source: "own", amount: 199000 },
] as const

export const sampleOrders: Order[] = Array.from({ length: 90 }, (_, day) => {
  const date = new Date(Date.parse(reportingDay) - day * 86400000).toISOString().slice(0, 10)
  return Array.from({ length: 2 + (day * 3) % 5 }, (_, index) => ({
    ...products[(day + index) % products.length],
    id: 2000 - day * 10 - index,
    date,
    delivered: day > 1 || index % 2 === 1,
  }))
}).flat()

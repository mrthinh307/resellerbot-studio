"use client"

import * as React from "react"
import { Area, AreaChart, CartesianGrid, XAxis } from "recharts"

import { useLocale } from "@/components/locale-provider"
import { formatVndString, type OverviewDailyPoint, type OverviewSource } from "@/lib/admin-api"
import { sourceMessageKeys } from "@/lib/dashboard-preview"
import { localeTag } from "@/lib/i18n/locale"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  ToggleGroup,
  ToggleGroupItem,
} from "@/components/ui/toggle-group"

const ranges = [
  { value: "7", labelKey: "dashboard.last7Days" },
  { value: "30", labelKey: "dashboard.last30Days" },
  { value: "90", labelKey: "dashboard.last3Months" },
] as const

export function ChartAreaInteractive({
  daily,
  totalNetRevenueVnd,
  scope,
  timeRange,
  onTimeRangeChange,
}: {
  daily: OverviewDailyPoint[]
  totalNetRevenueVnd: string
  scope: OverviewSource
  timeRange: "7" | "30" | "90"
  onTimeRangeChange: (next: "7" | "30" | "90") => void
}) {
  const { locale, t } = useLocale()
  const selectedRange = ranges.find((range) => range.value === timeRange) ?? ranges[1]
  const chartData = React.useMemo(
    () =>
      daily.map((row) => ({
        date: row.date,
        supplier: Number(row.supplier_revenue_vnd) || 0,
        own: Number(row.own_revenue_vnd) || 0,
        supplierRaw: row.supplier_revenue_vnd,
        ownRaw: row.own_revenue_vnd,
      })),
    [daily],
  )

  const chartConfig = {
    supplier: { label: t("source.supplierBot"), color: "var(--chart-1)" },
    own: { label: t("source.ownStock"), color: "var(--chart-2)" },
  } satisfies ChartConfig

  return (
    <Card className="@container/card sm:[--card-spacing:--spacing(6)]">
      <CardHeader>
        <CardTitle>{t("dashboard.dailyRevenue")}</CardTitle>
        <CardDescription aria-live="polite">
          {t("dashboard.total")}{" "}
          <strong className="font-bold">{formatVndString(totalNetRevenueVnd, locale)}</strong>
          {" · "}
          {t(sourceMessageKeys[scope])} · {t(selectedRange.labelKey)}
        </CardDescription>
        <CardAction>
          <ToggleGroup
            aria-label={t("dashboard.dateRange")}
            spacing={0}
            multiple={false}
            value={[timeRange]}
            onValueChange={(value) => {
              const next = value[0]
              if (next === "7" || next === "30" || next === "90") {
                onTimeRangeChange(next)
              }
            }}
            variant="outline"
            className="hidden *:data-[slot=toggle-group-item]:px-4! @[767px]/card:flex"
          >
            {ranges.map(({ value, labelKey }) => (
              <ToggleGroupItem key={value} value={value}>
                {t(labelKey)}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <Select
            value={timeRange}
            items={ranges.map(({ value, labelKey }) => ({ value, label: t(labelKey) }))}
            onValueChange={(value) => {
              if (value === "7" || value === "30" || value === "90") {
                onTimeRangeChange(value)
              }
            }}
          >
            <SelectTrigger
              className="flex w-fit **:data-[slot=select-value]:block **:data-[slot=select-value]:truncate @[767px]/card:hidden"
              size="sm"
              aria-label={t("dashboard.dateRange")}
            >
              <SelectValue placeholder={t(selectedRange.labelKey)} />
            </SelectTrigger>
            <SelectContent className="rounded-xl">
              {ranges.map(({ value, labelKey }) => (
                <SelectItem key={value} value={value} className="rounded-lg">
                  {t(labelKey)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardAction>
      </CardHeader>
      <CardContent className="px-2 pt-4 sm:px-6 sm:pt-6">
        <ChartContainer config={chartConfig} className="aspect-auto h-[250px] w-full">
          <AreaChart data={chartData}>
            <defs>
              <linearGradient id="fillSupplier" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="var(--color-supplier)" stopOpacity={1.0} />
                <stop offset="95%" stopColor="var(--color-supplier)" stopOpacity={0.1} />
              </linearGradient>
              <linearGradient id="fillOwn" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="var(--color-own)" stopOpacity={0.8} />
                <stop offset="95%" stopColor="var(--color-own)" stopOpacity={0.1} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} />
            <XAxis
              dataKey="date"
              tickLine={false}
              axisLine={false}
              tickMargin={8}
              minTickGap={32}
              tickFormatter={(value) => {
                const date = new Date(String(value))
                return date.toLocaleDateString(localeTag(locale), {
                  timeZone: "UTC",
                  month: "short",
                  day: "numeric",
                })
              }}
            />
            <ChartTooltip
              cursor={false}
              content={
                <ChartTooltipContent
                  labelFormatter={(value) =>
                    new Date(String(value)).toLocaleDateString(localeTag(locale), {
                      timeZone: "UTC",
                      month: "short",
                      day: "numeric",
                    })
                  }
                  formatter={(value, name, item) => {
                    const payload = item?.payload as
                      | { supplierRaw?: string; ownRaw?: string }
                      | undefined
                    const raw = name === "supplier" ? payload?.supplierRaw : payload?.ownRaw
                    return (
                      <span>
                        {chartConfig[name as keyof typeof chartConfig]?.label} ·{" "}
                        {formatVndString(raw ?? String(value), locale)}
                      </span>
                    )
                  }}
                  indicator="dot"
                />
              }
            />
            {scope !== "supplier" ? (
              <Area
                dataKey="own"
                type="natural"
                fill="url(#fillOwn)"
                stroke="var(--color-own)"
                stackId="a"
              />
            ) : null}
            {scope !== "own" ? (
              <Area
                dataKey="supplier"
                type="natural"
                fill="url(#fillSupplier)"
                stroke="var(--color-supplier)"
                stackId="a"
              />
            ) : null}
          </AreaChart>
        </ChartContainer>
      </CardContent>
    </Card>
  )
}

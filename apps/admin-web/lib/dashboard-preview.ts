import type { MessageKey } from "@/lib/i18n/locale"

export const sources = ["all", "supplier", "own"] as const
export type Source = (typeof sources)[number]
export type OrderSource = Exclude<Source, "all">

export const sourceMessageKeys: Record<Source, MessageKey> = {
  all: "source.all",
  supplier: "source.supplierBot",
  own: "source.ownStock",
}

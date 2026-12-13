import { formatMoney } from "@/lib/currency"
import type { Locale, MessageKey, Translator } from "@/lib/i18n/locale"

export type AdminUser = {
  id: number
  email: string
  display_name: string
  role: "super_admin" | "tenant_owner" | string
  tenant_id: number | null
  telegram_user_id: number | null
}

export type BotSummary = {
  id: number
  tenant_id: number
  name: string
  slug: string
  telegram_username: string | null
  status: string
  has_token: boolean
  is_verified: boolean
}

export type AdminSessionResponse = {
  user: AdminUser
  active_bot_id: number | null
  bots: BotSummary[]
}

export type BotStatus = "draft" | "active" | "paused" | "error"

export type BotItem = {
  id: number
  tenant_id: number
  tenant_name: string
  tenant_slug: string
  name: string
  slug: string
  has_token: boolean
  token_masked: string | null
  telegram_bot_id: number | null
  telegram_username: string | null
  owner_telegram_id: number | null
  status: BotStatus
  enabled_modules: string[]
  category_count: number
  product_count: number
}

export type PlatformUserItem = {
  id: number
  email: string
  display_name: string
  role: string
  tenant_id: number | null
  telegram_user_id: number | null
  is_active: boolean
}

export type TenantStatus = "active" | "suspended"

export type TenantItem = {
  id: number
  slug: string
  name: string
  status: TenantStatus
  max_bots: number
  bot_count: number
  users: PlatformUserItem[]
}

let activeBotHeaderId: number | null = null

export function setActiveBotHeader(botId: number | null): void {
  activeBotHeaderId = botId
}

export function getActiveBotHeader(): number | null {
  return activeBotHeaderId
}

export class AdminApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail?: string,
  ) {
    super(`Admin API responded with status ${status}${detail ? ` (${detail})` : ""}`)
  }
}

export async function adminRequest<T = void>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (activeBotHeaderId !== null && !headers.has("X-Bot-Id")) {
    headers.set("X-Bot-Id", String(activeBotHeaderId))
  }
  const response = await fetch(`/api/admin${path}`, { ...init, headers })
  if (!response.ok) {
    let detail: string | undefined
    const body: unknown = await response.json().catch(() => null)
    if (
      typeof body === "object" &&
      body !== null &&
      "detail" in body &&
      typeof body.detail === "string"
    ) {
      detail = body.detail
    }
    throw new AdminApiError(response.status, detail)
  }
  return response.status === 204 ? (undefined as T) : response.json()
}

export function adminRequestForBot<T = void>(
  botId: number | null,
  path: string,
  init?: RequestInit,
): Promise<T> {
  if (botId === null) return Promise.reject(new Error("No active bot selected"))

  const headers = new Headers(init?.headers)
  headers.set("X-Bot-Id", String(botId))
  return adminRequest<T>(path, { ...init, headers })
}

export function jsonRequest(method: "POST" | "PUT", body: object): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }
}

const DETAIL_MESSAGE_KEYS = new Map<string, MessageKey>([
  ["quota_exceeded", "api.quotaExceeded"],
  ["slug_exists", "api.slugExists"],
  ["email_exists", "api.emailExists"],
  ["invalid_bot_token", "api.invalidBotToken"],
  ["bot_token_changed", "api.botTokenChanged"],
  ["telegram_unreachable", "api.telegramUnreachable"],
  ["telegram_bot_already_connected", "api.telegramBotConflict"],
  ["bot_token_missing", "api.botTokenMissing"],
  ["invalid_current_password", "api.invalidCurrentPassword"],
  ["protected_bot", "api.protectedBot"],
  ["bot_required", "api.botRequired"],
  ["account_disabled", "login.accountDisabled"],
  ["forbidden", "api.forbidden"],
])

export function adminErrorText(error: unknown, t: Translator): string {
  if (error instanceof AdminApiError) {
    if (error.detail) {
      const detailKey = DETAIL_MESSAGE_KEYS.get(error.detail)
      if (detailKey) return t(detailKey)
    }
    if (error.status === 422) return t("api.validationError")
    if (error.status === 409) return t("api.categoryHasProducts")
    if (error.status === 404) return t("api.notFound")
    if (error.status === 403) return t("api.originNotAllowed")
  }
  return t("api.requestFailed")
}

export function formatVnd(amount: number, locale: Locale): string {
  return formatMoney(amount, locale, "VND")
}

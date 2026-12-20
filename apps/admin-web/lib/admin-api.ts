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
  setup_completed_steps: number
  setup_total_steps: number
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

export type BaseCurrencyMode = "locale_default" | "usd_only"

export type ActivationChannel = "email" | "phone" | "custom"

export type CompletionTemplatePair = {
  vi: string
  en: string
}

export type BotSettingsPayload = {
  shop_name: string
  tagline: string
  banner_data_url: string | null
  banner_file_name: string | null
  telegram_support: string
  zalo_support: string
  custom_support_message: string
  channel_link: string
  topic_id: string
  chat_id_or_username: string
  markup_percent: number | null
  base_currency: BaseCurrencyMode
  sync_source_notifications: boolean
  auto_sync_catalog: boolean
  catalog_category_rows: number
  catalog_category_columns: number
  require_channel_join: boolean
  restock_notifications: boolean
  broadcast_mirroring: boolean
  owner_order_alerts: boolean
  show_api_key_button: boolean
  completion_templates: Record<ActivationChannel, CompletionTemplatePair>
}

export type SupplierProviderType =
  | "auto"
  | "canboso_v2"
  | "internal_source_v1"
  | "generic_rest"

export type CategoryGroupingRule = {
  id: string
  category_name_vi: string
  category_name_en: string
  keywords: string[]
  product_types: string[]
}

export type CategoryGroupingConfig = {
  fallback_category_vi: string
  fallback_category_en: string
  rules: CategoryGroupingRule[]
}

export type GroupingBucketPreview = {
  category_name_vi: string
  category_name_en: string
  matched_count: number
  is_fallback: boolean
  sample_products: string[]
}

export type GroupingPreviewResponse = {
  total_products: number
  locked_count: number
  unmatched_count: number
  buckets: GroupingBucketPreview[]
}

export type GroupingApplyResponse = {
  source: SupplierSourceItem
  moved_count: number
  locked_count: number
  categories_created: number
  buckets: GroupingBucketPreview[]
}

export type SupplierSourceStatus = "connected" | "paused" | "error"

export type SupplierSourceItem = {
  id: number
  bot_id: number
  name: string
  provider_type: SupplierProviderType
  api_url: string
  api_key_masked: string
  status: SupplierSourceStatus
  balance_vnd: number
  catalog_count: number
  last_synced_at: string | null
  category_rules: CategoryGroupingConfig | null
}

export type ProductPricingMode = "manual" | "markup"

export type ProductItem = {
  id: number
  category_id: number
  category_name_en: string
  category_name_vi: string
  category_is_visible: boolean
  name_vi: string
  name_en: string
  description_vi: string
  description_en: string
  price_vnd: number
  sort_order: number
  is_visible: boolean
  source_id?: number | null
  source_name?: string | null
  external_product_id?: string | null
  external_product_type?: string | null
  source_price_vnd?: number | null
  stock_quantity?: number | null
  pricing_mode?: ProductPricingMode
  last_synced_at?: string | null
  category_locked: boolean
}

export type SupplierSyncResult = {
  source: SupplierSourceItem
  created: number
  updated: number
  out_of_stock: number
  total_remote: number
  balance_vnd: number
  restock_count: number
  notifications_sent: number
}

export type SetupStepKey =
  | "bot_token"
  | "shop_branding"
  | "pricing_or_source"
  | "catalog"
  | "activate"

export type SetupStepItem = {
  key: SetupStepKey
  required: boolean
  completed: boolean
}

export type BotSetupStatus = {
  completed_steps: number
  total_steps: number
  required_completed: number
  required_total: number
  can_activate: boolean
  is_active: boolean
  steps: SetupStepItem[]
}

export type BotConfigResponse = {
  bot_id: number
  name: string
  slug: string
  status: BotStatus
  has_token: boolean
  token_masked: string | null
  is_verified: boolean
  telegram_bot_id: number | null
  telegram_username: string | null
  owner_telegram_id: number | null
  settings: BotSettingsPayload
  sources: SupplierSourceItem[]
  setup: BotSetupStatus
}

export type BotConfigUpdatePayload = BotSettingsPayload & {
  owner_telegram_id: number | null
  bot_token?: string | null
  clear_token?: boolean
}

export type SupplierSourceCreatePayload = {
  name: string
  provider_type: SupplierProviderType
  api_url: string
  api_key: string
}

export type SupplierSourceUpdatePayload = {
  name: string
  provider_type: SupplierProviderType
  api_url: string
  api_key?: string | null
  status: SupplierSourceStatus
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

export function jsonRequest(method: "POST" | "PUT" | "DELETE", body?: object): RequestInit {
  if (body === undefined) {
    return { method }
  }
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
  ["banner_too_large", "api.bannerTooLarge"],
  ["invalid_banner_image", "api.invalidBannerImage"],
  ["invalid_source_url", "api.invalidSourceUrl"],
  ["setup_incomplete", "api.setupIncomplete"],
  ["source_not_found", "api.sourceNotFound"],
  ["invalid_zalo_support", "shopContent.invalidZaloPhone"],
  ["supplier_auth_failed", "api.supplierAuthFailed"],
  ["supplier_rate_limited", "api.supplierRateLimited"],
  ["supplier_unreachable", "api.supplierUnreachable"],
  ["supplier_provider_unsupported", "api.supplierProviderUnsupported"],
  ["supplier_autodetect_failed", "api.supplierAutodetectFailed"],
  ["supplier_error", "api.supplierError"],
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

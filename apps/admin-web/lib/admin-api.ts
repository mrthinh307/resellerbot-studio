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

export type CategoryColor = "default" | "success" | "danger" | "primary"
export type CategoryColors = {
  enabled: boolean
  in_stock: CategoryColor
  out_of_stock: CategoryColor
  empty: CategoryColor
}

export type BotSettingsPayload = {
  category_colors: CategoryColors
  show_out_of_stock_products: boolean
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

export type ProductFulfillmentMode = "manual" | "inventory" | "unconfigured" | "supplier"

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
  fulfillment_mode?: ProductFulfillmentMode
  unit_cost_vnd?: number | null
  last_synced_at?: string | null
  category_locked: boolean
}

// ---------------------------------------------------------------------------
// Banking & Webhook Settings
// ---------------------------------------------------------------------------

export type BankEnvironment = "test" | "live"

export type BankSettings = {
  bot_id?: string
  provider: string
  environment: BankEnvironment
  bank_code: string
  account_number: string
  account_name: string
  is_enabled: boolean
  has_webhook_secret: boolean
  version: number
  webhook_url: string | null
  updated_at: string | null
}

export type BankSettingsUpdatePayload = {
  expected_version: number
  environment: BankEnvironment
  bank_code: string
  account_number: string
  account_name: string
  webhook_secret?: string
  clear_webhook_secret?: boolean
  is_enabled: boolean
}

export type BankEventStatus = "needs_review" | "anomaly" | "credited" | "rejected" | string

export type BankEventItem = {
  id: string
  bot_id: string
  provider: string
  environment: string
  provider_transaction_id: string
  amount_vnd: string
  account_number: string
  bank_code: string
  detected_code: string | null
  transferred_at: string
  status: BankEventStatus
  reason_code: string
  matched_topup_id: string | null
  matched_user_id: string | null
  wallet_transaction_id: string | null
  resolved_by_user_id: number | null
  resolution_reason: string
  resolved_at: string | null
  created_at: string
}

export type BankEventPage = {
  items: BankEventItem[]
  total: number
  limit: number
  offset: number
}

export type BankEventResolvePayload = {
  decision: "credit" | "reject"
  telegram_user_id?: string
  reason: string
  idempotency_key: string
}

// ---------------------------------------------------------------------------
// Store Overview & Operational Health
// ---------------------------------------------------------------------------

export type OverviewSource = "all" | "supplier" | "own"

export type OverviewDailyPoint = {
  date: string
  supplier_revenue_vnd: string
  own_revenue_vnd: string
  net_revenue_vnd: string
  gross_profit_vnd: string
  order_count: number
  refunded_count: number
}

export type OverviewOrderCounts = {
  pending?: number
  processing?: number
  completed?: number
  failed?: number
  refunded?: number
  [key: string]: number | undefined
}

export type OverviewHealth = {
  ledger_discrepancy_count: number
  paid_unsettled_orders_count: number
  needs_reconciliation_orders_count: number
  expired_lease_jobs_count: number
  needs_attention_jobs_count: number
  expired_reservations_count: number
  pending_bank_reviews_count: number
  missing_owner_alert_target: boolean
}

export type OverviewResponse = {
  start_date: string
  end_date: string
  source: OverviewSource
  timezone: string
  currency: string
  gross_revenue_vnd: string
  refunded_revenue_vnd: string
  net_revenue_vnd: string
  actual_cost_vnd: string
  recovered_cost_vnd: string
  gross_profit_vnd: string
  missing_cost_orders: number
  order_counts: OverviewOrderCounts
  orders_created_count: number
  refunds_in_period_count: number
  daily: OverviewDailyPoint[]
  health: OverviewHealth
}

// ---------------------------------------------------------------------------
// Customers & Wallets
// ---------------------------------------------------------------------------

export type CustomerSummaryItem = {
  bot_id: string
  telegram_user_id: string
  language: string | null
  balance_vnd: string
  deposit_code: string | null
  has_wallet: boolean
  updated_at: string | null
}

export type CustomerPage = {
  items: CustomerSummaryItem[]
  total: number
  limit: number
  offset: number
}

export type CustomerWallet = {
  bot_id: string
  telegram_user_id: string
  balance_vnd: string
  deposit_code: string | null
  has_wallet: boolean
  last_entry_seq: number
  updated_at: string | null
}

export type WalletTransactionItem = {
  id: string
  bot_id: string
  telegram_user_id: string
  seq: number
  kind: string
  delta_vnd: string
  balance_after_vnd: string
  idempotency_key: string
  ref_type: string
  ref_id: string
  actor_kind: string
  actor_id: string | null
  reason: string
  created_at: string
}

export type WalletTransactionPage = {
  items: WalletTransactionItem[]
  total: number
  limit: number
  offset: number
}

export type WalletAdjustmentPayload = {
  delta_vnd: string
  reason: string
  idempotency_key: string
}

export type WalletAdjustmentResponse = {
  transaction_id: string
  bot_id: string
  telegram_user_id: string
  seq: number
  kind: string
  delta_vnd: string
  balance_after_vnd: string
  idempotency_key: string
  ref_type: string
  ref_id: string
  replayed: boolean
}

// ---------------------------------------------------------------------------
// Orders & Fulfillment
// ---------------------------------------------------------------------------

export type OrderStatus = "pending" | "processing" | "completed" | "failed" | "refunded" | string

export type OrderSummaryItem = {
  id: string
  bot_id: string
  order_code: string
  telegram_user_id: string
  product_id: string
  product_name_vi: string
  product_name_en: string
  fulfillment_mode: ProductFulfillmentMode | string
  source_origin: "supplier" | "own" | string
  source_provider: string | null
  quantity: number
  unit_price_vnd: string
  total_vnd: string
  expected_cost_vnd: string | null
  actual_cost_vnd: string | null
  recovered_cost_vnd: string
  profit_vnd: string | null
  display_currency: string
  display_amount: string
  payment_channel: string
  status: OrderStatus
  delivery_status: string
  needs_reconciliation: boolean
  error_code: string | null
  version: number
  created_at: string
  paid_at: string | null
  completed_at: string | null
  failed_at: string | null
  refunded_at: string | null
}

export type OrderPage = {
  items: OrderSummaryItem[]
  total: number
  limit: number
  offset: number
}

export type SupplierPurchaseInfo = {
  status: string
  provider_type: string
  external_order_code: string | null
  attempts: number
  actual_cost_amount: string | null
  actual_cost_currency: string | null
  actual_cost_vnd: string | null
  last_error_code: string | null
  next_reconcile_at: string | null
  called_at: string | null
  updated_at: string
}

export type OrderDetail = OrderSummaryItem & {
  locale: string
  base_currency: string
  exchange_rate: number
  was_completed: boolean
  evidence_code: string | null
  has_delivery: boolean
  delivery_parts_sent: number
  delivery_parts_total: number
  requirements_snapshot: Record<string, unknown> | null
  masked_customer_answers: Record<string, unknown> | null
  allowed_actions: string[]
  supplier_purchase: SupplierPurchaseInfo | null
  updated_at: string
}

export type OrderDeliverPayload = {
  content: string
  idempotency_key: string
  expected_version: number
}

export type OrderRefundPayload = {
  reason: string
  idempotency_key: string
  expected_version: number
  recover_cost: boolean
}

export type OrderResendPayload = {
  idempotency_key: string
}

export type OrderReconcilePayload = {
  resolution: "complete" | "reject"
  evidence_code: string
  content?: string
  actual_cost_vnd?: string
  reason?: string
  recover_cost: boolean
  idempotency_key: string
  expected_version: number
}

export type FulfillmentActionResponse = {
  order_id: string
  order_code: string
  status: string
  delivery_status: string
  actual_cost_vnd: string | null
  profit_vnd: string | null
  version: number
  replayed: boolean
}

export type RefundActionResponse = {
  order_id: string
  order_code: string
  status: string
  refunded_vnd: string
  transaction_id: string
  recovered_cost_vnd: string
  version: number
  replayed: boolean
}

export type ResendActionResponse = {
  order_id: string
  enqueued: boolean
}

// ---------------------------------------------------------------------------
// Inventory
// ---------------------------------------------------------------------------

export type InventoryBatchSummary = {
  batch_key: string
  total_count: number
  available_count: number
  reserved_count: number
  sold_count: number
  unit_cost_vnd: string
  created_at: string
}

export type InventoryProductItem = {
  product_id: string
  product_name_vi: string
  product_name_en: string
  fulfillment_mode: ProductFulfillmentMode | string
  available_count: number
  reserved_count: number
  sold_count: number
  recent_batches: InventoryBatchSummary[]
}

export type InventoryPage = {
  items: InventoryProductItem[]
  total: number
  limit: number
  offset: number
}

export type InventoryImportPayload = {
  product_id: string
  lines: string[]
  unit_cost_vnd: string
  batch_key: string
}

export type InventoryImportResponse = {
  product_id: string
  batch_key: string
  imported_count: number
  duplicate_count: number
  skipped_empty_count: number
  total_available: number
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

export type BotConfigUpdatePayload = Omit<BotSettingsPayload, "category_colors" | "show_out_of_stock_products"> & {
  category_colors?: CategoryColors
  show_out_of_stock_products?: boolean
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
  ["product_fulfillment_locked", "api.productFulfillmentLocked"],
  ["invalid_fulfillment_mode", "api.invalidFulfillmentMode"],
  ["insufficient_balance", "api.insufficientBalance"],
  ["bank_settings_conflict", "api.versionConflict"],
  ["bank_account_in_use", "api.bankAccountInUse"],
  ["bank_event_conflict", "api.bankEventConflict"],
  ["bank_event_not_found", "api.notFound"],
  ["bank_event_not_resolvable", "api.bankEventNotResolvable"],
  ["invalid_bank_account", "api.invalidBankAccount"],
  ["invalid_bank_code", "api.invalidBankCode"],
  ["invalid_delta_vnd", "api.invalidDeltaVnd"],
  ["invalid_unit_cost_vnd", "api.invalidUnitCostVnd"],
  ["invalid_user_id", "api.invalidUserId"],
  ["inventory_mode_required", "api.inventoryModeRequired"],
  ["order_conflict", "api.versionConflict"],
  ["version_conflict", "api.versionConflict"],
  ["wallet_conflict", "api.versionConflict"],
  ["customer_not_found", "api.customerNotFound"],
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

export function parseVndBigInt(value: string | number | null | undefined): bigint | null {
  if (value === null || value === undefined) return null
  if (typeof value === "number") {
    return Number.isSafeInteger(value) ? BigInt(value) : null
  }
  const trimmed = value.trim()
  if (!/^[+-]?\d+$/.test(trimmed)) return null
  try {
    return BigInt(trimmed)
  } catch {
    return null
  }
}

export function formatVndString(
  amount: string | number | null | undefined,
  locale: Locale,
  options?: { signed?: boolean },
): string {
  const parsed = parseVndBigInt(amount)
  if (parsed === null) return "—"
  const negative = parsed < BigInt(0)
  const abs = negative ? -parsed : parsed
  const digits = abs.toString()
  const sep = locale === "vi" ? "." : ","
  const grouped = digits.replace(/\B(?=(\d{3})+(?!\d))/g, sep)
  const prefix = negative ? "-" : options?.signed && parsed > BigInt(0) ? "+" : ""
  return `${prefix}${grouped} VND`
}

export function createIdempotencyKey(prefix = "adm"): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}_${crypto.randomUUID()}`
  }
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`
}

// ---------------------------------------------------------------------------
// Commerce API Functions (always scoped with explicit bot_id + X-Bot-Id)
// ---------------------------------------------------------------------------

export function fetchBankSettings(botId: number, signal?: AbortSignal): Promise<BankSettings> {
  return adminRequestForBot<BankSettings>(botId, `/bots/${botId}/bank-settings`, { signal })
}

export function updateBankSettings(
  botId: number,
  payload: BankSettingsUpdatePayload,
): Promise<BankSettings> {
  return adminRequestForBot<BankSettings>(
    botId,
    `/bots/${botId}/bank-settings`,
    jsonRequest("PUT", payload),
  )
}

export function fetchBankEvents(
  botId: number,
  params: { status?: string; reason_code?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<BankEventPage> {
  const qs = new URLSearchParams()
  if (params.status) qs.set("status", params.status)
  if (params.reason_code) qs.set("reason_code", params.reason_code)
  qs.set("limit", String(params.limit ?? 20))
  qs.set("offset", String(params.offset ?? 0))
  return adminRequestForBot<BankEventPage>(botId, `/bots/${botId}/bank-events?${qs}`, { signal })
}

export function fetchBankEventDetail(
  botId: number,
  eventId: string,
  signal?: AbortSignal,
): Promise<BankEventItem> {
  return adminRequestForBot<BankEventItem>(botId, `/bots/${botId}/bank-events/${eventId}`, {
    signal,
  })
}

export function resolveBankEvent(
  botId: number,
  eventId: string,
  payload: BankEventResolvePayload,
): Promise<BankEventItem> {
  return adminRequestForBot<BankEventItem>(
    botId,
    `/bots/${botId}/bank-events/${eventId}/resolve`,
    jsonRequest("POST", payload),
  )
}

export function fetchStoreOverview(
  botId: number,
  params: { start_date?: string; end_date?: string; source?: OverviewSource },
  signal?: AbortSignal,
): Promise<OverviewResponse> {
  const qs = new URLSearchParams()
  if (params.start_date) qs.set("start_date", params.start_date)
  if (params.end_date) qs.set("end_date", params.end_date)
  if (params.source) qs.set("source", params.source)
  const suffix = qs.toString() ? `?${qs}` : ""
  return adminRequestForBot<OverviewResponse>(botId, `/bots/${botId}/overview${suffix}`, { signal })
}

export function fetchCustomers(
  botId: number,
  params: { search?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<CustomerPage> {
  const qs = new URLSearchParams()
  if (params.search) qs.set("search", params.search)
  qs.set("limit", String(params.limit ?? 20))
  qs.set("offset", String(params.offset ?? 0))
  return adminRequestForBot<CustomerPage>(botId, `/bots/${botId}/customers?${qs}`, { signal })
}

export function fetchCustomerWallet(
  botId: number,
  userId: string,
  signal?: AbortSignal,
): Promise<CustomerWallet> {
  return adminRequestForBot<CustomerWallet>(botId, `/bots/${botId}/customers/${userId}/wallet`, {
    signal,
  })
}

export function fetchWalletTransactions(
  botId: number,
  userId: string,
  params: { limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<WalletTransactionPage> {
  const qs = new URLSearchParams({
    limit: String(params.limit ?? 20),
    offset: String(params.offset ?? 0),
  })
  return adminRequestForBot<WalletTransactionPage>(
    botId,
    `/bots/${botId}/customers/${userId}/transactions?${qs}`,
    { signal },
  )
}

export function createWalletAdjustment(
  botId: number,
  userId: string,
  payload: WalletAdjustmentPayload,
): Promise<WalletAdjustmentResponse> {
  return adminRequestForBot<WalletAdjustmentResponse>(
    botId,
    `/bots/${botId}/customers/${userId}/adjustments`,
    jsonRequest("POST", payload),
  )
}

export function fetchOrders(
  botId: number,
  params: {
    status?: string
    source?: string
    start_date?: string
    end_date?: string
    search?: string
    needs_reconciliation?: boolean
    limit?: number
    offset?: number
  },
  signal?: AbortSignal,
): Promise<OrderPage> {
  const qs = new URLSearchParams()
  if (params.status) qs.set("status", params.status)
  if (params.source) qs.set("source", params.source)
  if (params.start_date) qs.set("start_date", params.start_date)
  if (params.end_date) qs.set("end_date", params.end_date)
  if (params.search) qs.set("search", params.search)
  if (params.needs_reconciliation === true) qs.set("needs_reconciliation", "true")
  qs.set("limit", String(params.limit ?? 20))
  qs.set("offset", String(params.offset ?? 0))
  return adminRequestForBot<OrderPage>(botId, `/bots/${botId}/orders?${qs}`, { signal })
}

export function fetchOrderDetail(
  botId: number,
  orderId: string,
  signal?: AbortSignal,
): Promise<OrderDetail> {
  return adminRequestForBot<OrderDetail>(botId, `/bots/${botId}/orders/${orderId}`, { signal })
}

export function deliverOrderManual(
  botId: number,
  orderId: string,
  payload: OrderDeliverPayload,
): Promise<FulfillmentActionResponse> {
  return adminRequestForBot<FulfillmentActionResponse>(
    botId,
    `/bots/${botId}/orders/${orderId}/deliver`,
    jsonRequest("POST", payload),
  )
}

export function refundOrder(
  botId: number,
  orderId: string,
  payload: OrderRefundPayload,
): Promise<RefundActionResponse> {
  return adminRequestForBot<RefundActionResponse>(
    botId,
    `/bots/${botId}/orders/${orderId}/refund`,
    jsonRequest("POST", payload),
  )
}

export function resendOrderDelivery(
  botId: number,
  orderId: string,
  payload: OrderResendPayload,
): Promise<ResendActionResponse> {
  return adminRequestForBot<ResendActionResponse>(
    botId,
    `/bots/${botId}/orders/${orderId}/resend`,
    jsonRequest("POST", payload),
  )
}

export function reconcileOrder(
  botId: number,
  orderId: string,
  payload: OrderReconcilePayload,
): Promise<FulfillmentActionResponse> {
  return adminRequestForBot<FulfillmentActionResponse>(
    botId,
    `/bots/${botId}/orders/${orderId}/reconcile`,
    jsonRequest("POST", payload),
  )
}

export function fetchInventory(
  botId: number,
  params: { product_id?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<InventoryPage> {
  const qs = new URLSearchParams()
  if (params.product_id) qs.set("product_id", params.product_id)
  qs.set("limit", String(params.limit ?? 50))
  qs.set("offset", String(params.offset ?? 0))
  return adminRequestForBot<InventoryPage>(botId, `/bots/${botId}/inventory?${qs}`, { signal })
}

export function importInventory(
  botId: number,
  payload: InventoryImportPayload,
): Promise<InventoryImportResponse> {
  return adminRequestForBot<InventoryImportResponse>(
    botId,
    `/bots/${botId}/inventory/import`,
    jsonRequest("POST", payload),
  )
}

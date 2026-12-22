"use client"

import { useRouter } from "next/navigation"
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react"
import { toast } from "sonner"

import { useAdminSession } from "@/components/admin-session-provider"
import { useCurrency } from "@/components/currency-provider"
import { useLocale } from "@/components/locale-provider"
import { invalidatePaginatedScope } from "@/lib/use-paginated-resource"
import {
  AdminApiError,
  adminErrorText,
  adminRequestForBot,
  jsonRequest,
  type ActivationChannel,
  type BaseCurrencyMode,
  type BotConfigResponse,
  type BotConfigUpdatePayload,
  type BotItem,
  type BotSetupStatus,
  type BotStatus,
  type CategoryGroupingConfig,
  type CompletionTemplatePair,
  type GroupingApplyResponse,
  type GroupingPreviewResponse,
  type SupplierProviderType,
  type SupplierSourceItem,
  type SupplierSyncResult,
} from "@/lib/admin-api"

export type { ActivationChannel, BaseCurrencyMode, CompletionTemplatePair }

export type TelegramVerificationState = "unverified" | "verified" | "invalid"

export type BotConfigDraft = {
  pendingBotToken: string
  ownerTelegramUserId: string
  markupPercent: string
  channelLink: string
  topicId: string
  chatIdOrUsername: string
  syncSourceNotifications: boolean
  autoSyncCatalog: boolean
  catalogCategoryRows: string
  catalogCategoryColumns: string
  requireChannelJoin: boolean
  restockNotifications: boolean
  broadcastMirroring: boolean
  ownerOrderAlerts: boolean
  showApiKeyButton: boolean
  baseCurrency: BaseCurrencyMode
  shopName: string
  bannerDataUrl: string | null
  bannerFileName: string | null
  telegramSupport: string
  zaloSupport: string
  tagline: string
  customSupportMessage: string
  completionTemplates: Record<ActivationChannel, CompletionTemplatePair>
}

export const DEFAULT_COMPLETION_TEMPLATES: Record<ActivationChannel, CompletionTemplatePair> = {
  email: {
    vi: "🎉 Đơn hàng {order_code} tại {shop} đã kích hoạt thành công!\n\nSản phẩm: {product}\nEmail kích hoạt: {email}\nCảm ơn bạn đã tin tưởng và ủng hộ!",
    en: "🎉 Order {order_code} at {shop} has been activated!\n\nProduct: {product}\nActivation email: {email}\nThank you for shopping with us!",
  },
  phone: {
    vi: "🎉 Đơn hàng {order_code} tại {shop} đã kích hoạt thành công!\n\nSản phẩm: {product}\nSố điện thoại: {phone}\nCảm ơn bạn đã tin tưởng và ủng hộ!",
    en: "🎉 Order {order_code} at {shop} has been activated!\n\nProduct: {product}\nPhone number: {phone}\nThank you for shopping with us!",
  },
  custom: {
    vi: "🎉 Đơn hàng {order_code} tại {shop} đã hoàn tất!\n\nSản phẩm: {product}\nThông tin kích hoạt: {target}\nCảm ơn bạn đã tin tưởng và ủng hộ!",
    en: "🎉 Order {order_code} at {shop} is complete!\n\nProduct: {product}\nActivation target: {target}\nThank you for shopping with us!",
  },
}

const DEFAULT_BOT_DRAFT: BotConfigDraft = {
  pendingBotToken: "",
  ownerTelegramUserId: "",
  markupPercent: "",
  channelLink: "",
  topicId: "",
  chatIdOrUsername: "",
  syncSourceNotifications: true,
  autoSyncCatalog: true,
  catalogCategoryRows: "4",
  catalogCategoryColumns: "2",
  requireChannelJoin: false,
  restockNotifications: false,
  broadcastMirroring: false,
  ownerOrderAlerts: true,
  showApiKeyButton: true,
  baseCurrency: "locale_default",
  shopName: "",
  bannerDataUrl: null,
  bannerFileName: null,
  telegramSupport: "",
  zaloSupport: "",
  tagline: "",
  customSupportMessage: "",
  completionTemplates: DEFAULT_COMPLETION_TEMPLATES,
}

export function calculateResellerPrice(sourcePriceVnd: number, markupPercent: string): number {
  const trimmed = markupPercent.trim()
  if (!trimmed) {
    return sourcePriceVnd + 10_000
  }

  const pct = Number(trimmed)
  if (!Number.isFinite(pct) || pct < 0) {
    return sourcePriceVnd + 10_000
  }

  const raw = sourcePriceVnd * (1 + pct / 100)
  return Math.floor((raw + 500) / 1000) * 1000
}

function cloneDefaultDraft(): BotConfigDraft {
  return {
    ...DEFAULT_BOT_DRAFT,
    completionTemplates: {
      email: { ...DEFAULT_COMPLETION_TEMPLATES.email },
      phone: { ...DEFAULT_COMPLETION_TEMPLATES.phone },
      custom: { ...DEFAULT_COMPLETION_TEMPLATES.custom },
    },
  }
}

function draftFromResponse(config: BotConfigResponse): BotConfigDraft {
  return {
    pendingBotToken: "",
    ownerTelegramUserId: config.owner_telegram_id !== null ? String(config.owner_telegram_id) : "",
    markupPercent:
      config.settings.markup_percent !== null ? String(config.settings.markup_percent) : "",
    channelLink: config.settings.channel_link,
    topicId: config.settings.topic_id,
    chatIdOrUsername: config.settings.chat_id_or_username,
    syncSourceNotifications: config.settings.sync_source_notifications,
    autoSyncCatalog: config.settings.auto_sync_catalog,
    catalogCategoryRows: String(config.settings.catalog_category_rows),
    catalogCategoryColumns: String(config.settings.catalog_category_columns),
    requireChannelJoin: config.settings.require_channel_join,
    restockNotifications: config.settings.restock_notifications,
    broadcastMirroring: config.settings.broadcast_mirroring,
    ownerOrderAlerts: config.settings.owner_order_alerts,
    showApiKeyButton: config.settings.show_api_key_button,
    baseCurrency: config.settings.base_currency,
    shopName: config.settings.shop_name,
    bannerDataUrl: config.settings.banner_data_url,
    bannerFileName: config.settings.banner_file_name,
    telegramSupport: config.settings.telegram_support,
    zaloSupport: config.settings.zalo_support,
    tagline: config.settings.tagline,
    customSupportMessage: config.settings.custom_support_message,
    completionTemplates: {
      email: { ...config.settings.completion_templates.email },
      phone: { ...config.settings.completion_templates.phone },
      custom: { ...config.settings.completion_templates.custom },
    },
  }
}

type BotConfigContextValue = {
  botId: number | null
  botName: string
  savedBanner: string | null
  botSlug: string
  botStatus: BotStatus
  hasToken: boolean
  tokenMasked: string | null
  isVerified: boolean
  telegramUsername: string | null
  telegramVerification: TelegramVerificationState
  sources: SupplierSourceItem[]
  setup: BotSetupStatus | null
  state: BotConfigDraft
  loading: boolean
  loadError: string | null
  saving: boolean
  verifying: boolean
  resetting: boolean
  activating: boolean
  testingSourceId: number | null
  syncingSourceId: number | null
  isDirty: boolean
  reload: () => Promise<void>
  updateField: <K extends keyof BotConfigDraft>(key: K, value: BotConfigDraft[K]) => void
  updateTemplate: (channel: ActivationChannel, lang: "vi" | "en", value: string) => void
  resetTemplates: () => void
  addSource: (input: {
    name: string
    providerType: SupplierProviderType
    apiUrl: string
    apiKey: string
  }) => Promise<void>
  removeSource: (id: number) => Promise<void>
  testSource: (sourceId: number) => Promise<void>
  syncSource: (sourceId: number) => Promise<SupplierSyncResult | null>
  loadGroupingPreset: () => Promise<CategoryGroupingConfig>
  previewSourceGrouping: (
    sourceId: number,
    config: CategoryGroupingConfig,
  ) => Promise<GroupingPreviewResponse>
  applySourceGrouping: (
    sourceId: number,
    config: CategoryGroupingConfig,
  ) => Promise<GroupingApplyResponse | null>
  testTelegramConnection: () => Promise<void>
  saveConfig: () => Promise<boolean>
  resetDefaults: () => Promise<void>
  activateBot: () => Promise<void>
}

const BotConfigContext = createContext<BotConfigContextValue | null>(null)

export function BotConfigProvider({ children }: { children: ReactNode }) {
  const { user, activeBotId } = useAdminSession()
  const scopeKey = `${user.id}:${activeBotId ?? "none"}`

  return (
    <ScopedBotConfigProvider key={scopeKey} botId={activeBotId}>
      {children}
    </ScopedBotConfigProvider>
  )
}

function ScopedBotConfigProvider({
  children,
  botId,
}: {
  children: ReactNode
  botId: number | null
}) {
  const router = useRouter()
  const { t } = useLocale()
  const { formatPrice } = useCurrency()
  const { refreshSession } = useAdminSession()

  const [serverConfig, setServerConfig] = useState<BotConfigResponse | null>(null)
  const [state, setState] = useState<BotConfigDraft>(() => cloneDefaultDraft())
  const [savedJson, setSavedJson] = useState<string>(() => JSON.stringify(cloneDefaultDraft()))
  const [loading, setLoading] = useState<boolean>(botId !== null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const [saving, setSaving] = useState(false)
  const [verifying, setVerifying] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [activating, setActivating] = useState(false)
  const [testingSourceId, setTestingSourceId] = useState<number | null>(null)
  const [syncingSourceId, setSyncingSourceId] = useState<number | null>(null)
  const [verificationFailed, setVerificationFailed] = useState(false)

  const applyFullResponse = useCallback((config: BotConfigResponse) => {
    const nextDraft = draftFromResponse(config)
    setServerConfig(config)
    setState(nextDraft)
    setSavedJson(JSON.stringify(nextDraft))
    setVerificationFailed(false)
  }, [])

  useEffect(() => {
    if (botId === null) return

    const controller = new AbortController()
    async function load() {
      try {
        const config = await adminRequestForBot<BotConfigResponse>(botId, `/bots/${botId}/config`, {
          signal: controller.signal,
        })
        if (controller.signal.aborted) return
        applyFullResponse(config)
        setLoadError(null)
        setLoading(false)
      } catch (error) {
        if (controller.signal.aborted) return
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
          return
        }
        setLoadError(adminErrorText(error, t))
        setLoading(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [applyFullResponse, botId, refreshTick, router, t])

  const reload = useCallback(async () => {
    if (botId === null) return
    setLoading(true)
    setLoadError(null)
    setRefreshTick((tick) => tick + 1)
  }, [botId])

  const refreshServerSnapshotOnly = useCallback(async () => {
    if (botId === null) return
    const config = await adminRequestForBot<BotConfigResponse>(botId, `/bots/${botId}/config`)
    setServerConfig(config)
  }, [botId])

  const isDirty = useMemo(() => JSON.stringify(state) !== savedJson, [state, savedJson])

  const updateField = useCallback(
    <K extends keyof BotConfigDraft>(key: K, value: BotConfigDraft[K]) => {
      if (key === "pendingBotToken") {
        setVerificationFailed(false)
      }
      setState((prev) => ({
        ...prev,
        [key]: value,
      }))
    },
    [],
  )

  const updateTemplate = useCallback(
    (channel: ActivationChannel, lang: "vi" | "en", value: string) => {
      setState((prev) => ({
        ...prev,
        completionTemplates: {
          ...prev.completionTemplates,
          [channel]: {
            ...prev.completionTemplates[channel],
            [lang]: value,
          },
        },
      }))
    },
    [],
  )

  const resetTemplates = useCallback(() => {
    setState((prev) => ({
      ...prev,
      completionTemplates: {
        email: { ...DEFAULT_COMPLETION_TEMPLATES.email },
        phone: { ...DEFAULT_COMPLETION_TEMPLATES.phone },
        custom: { ...DEFAULT_COMPLETION_TEMPLATES.custom },
      },
    }))
    toast.success(t("botConfig.templatesRestored"))
  }, [t])

  const saveConfig = useCallback(async (): Promise<boolean> => {
    if (botId === null) {
      toast.error(t("api.botRequired"))
      return false
    }

    const trimmedOwnerId = state.ownerTelegramUserId.trim()
    let ownerTelegramId: number | null = null
    if (trimmedOwnerId) {
      if (!/^[1-9]\d*$/.test(trimmedOwnerId) || !Number.isSafeInteger(Number(trimmedOwnerId))) {
        toast.error(t("botConfig.invalidOwnerId"))
        return false
      }
      ownerTelegramId = Number(trimmedOwnerId)
    }

    const trimmedMarkup = state.markupPercent.trim()
    let markupPercent: number | null = null
    if (trimmedMarkup) {
      if (!/^\d+$/.test(trimmedMarkup)) {
        toast.error(t("botConfig.invalidMarkup"))
        return false
      }
      const parsedMarkup = Number(trimmedMarkup)
      if (!Number.isInteger(parsedMarkup) || parsedMarkup < 0 || parsedMarkup > 1000) {
        toast.error(t("botConfig.invalidMarkup"))
        return false
      }
      markupPercent = parsedMarkup
    }

    const trimmedShopName = state.shopName.trim()
    if (!trimmedShopName) {
      toast.error(t("shopContent.nameRequired"))
      return false
    }

    const trimmedZalo = state.zaloSupport.trim()
    if (trimmedZalo && !/^\d{10}$/.test(trimmedZalo)) {
      toast.error(t("shopContent.invalidZaloPhone"))
      return false
    }

    const trimmedToken = state.pendingBotToken.trim()

    setSaving(true)
    try {
      const latest = await adminRequestForBot<BotConfigResponse>(botId, `/bots/${botId}/config`)
      const payload: BotConfigUpdatePayload = {
        owner_telegram_id: ownerTelegramId,
        bot_token: trimmedToken || null,
        shop_name: trimmedShopName,
        tagline: state.tagline,
        banner_data_url: state.bannerDataUrl,
        banner_file_name: state.bannerFileName,
        telegram_support: state.telegramSupport,
        zalo_support: trimmedZalo,
        custom_support_message: state.customSupportMessage,
        channel_link: state.channelLink,
        topic_id: state.topicId,
        chat_id_or_username: state.chatIdOrUsername,
        markup_percent: markupPercent,
        base_currency: state.baseCurrency,
        sync_source_notifications: state.syncSourceNotifications,
        auto_sync_catalog: state.autoSyncCatalog,
        catalog_category_rows: latest.settings.catalog_category_rows,
        catalog_category_columns: latest.settings.catalog_category_columns,
        show_out_of_stock_products: latest.settings.show_out_of_stock_products,
        require_channel_join: state.requireChannelJoin,
        restock_notifications: state.restockNotifications,
        broadcast_mirroring: state.broadcastMirroring,
        owner_order_alerts: state.ownerOrderAlerts,
        show_api_key_button: state.showApiKeyButton,
        completion_templates: {
          email: { ...state.completionTemplates.email },
          phone: { ...state.completionTemplates.phone },
          custom: { ...state.completionTemplates.custom },
        },
      }
      const updated = await adminRequestForBot<BotConfigResponse>(
        botId,
        `/bots/${botId}/config`,
        jsonRequest("PUT", payload),
      )
      applyFullResponse(updated)
      invalidatePaginatedScope(botId)
      await refreshSession()
      toast.success(t("botConfig.saved"))
      return true
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 401) {
        router.replace("/login")
        return false
      }
      toast.error(adminErrorText(error, t))
      return false
    } finally {
      setSaving(false)
    }
  }, [applyFullResponse, botId, refreshSession, router, state, t])

  const testTelegramConnection = useCallback(async () => {
    if (botId === null) {
      toast.error(t("api.botRequired"))
      return
    }

    const trimmedToken = state.pendingBotToken.trim()
    const hasSavedToken = serverConfig?.has_token ?? false
    if (!trimmedToken && !hasSavedToken) {
      setVerificationFailed(true)
      toast.error(t("api.botTokenMissing"))
      return
    }

    setVerifying(true)
    setVerificationFailed(false)
    try {
      const verifiedBot = await adminRequestForBot<BotItem>(
        botId,
        `/bots/${botId}/verify-token`,
        jsonRequest("POST", trimmedToken ? { bot_token: trimmedToken } : {}),
      )
      await refreshServerSnapshotOnly()
      setState((prev) => ({ ...prev, pendingBotToken: "" }))
      await refreshSession()
      if (verifiedBot.telegram_username) {
        toast.success(t("botConfig.tokenVerifiedAs", { username: verifiedBot.telegram_username }))
      } else {
        toast.success(t("botConfig.tokenVerified"))
      }
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 401) {
        router.replace("/login")
        return
      }
      setVerificationFailed(true)
      toast.error(adminErrorText(error, t))
    } finally {
      setVerifying(false)
    }
  }, [
    botId,
    refreshServerSnapshotOnly,
    refreshSession,
    router,
    serverConfig?.has_token,
    state.pendingBotToken,
    t,
  ])

  const addSource = useCallback(
    async (input: {
      name: string
      providerType: SupplierProviderType
      apiUrl: string
      apiKey: string
    }) => {
      if (botId === null) {
        throw new Error("No active bot selected")
      }

      try {
        const created = await adminRequestForBot<SupplierSourceItem>(
          botId,
          `/bots/${botId}/sources`,
          jsonRequest("POST", {
            name: input.name.trim(),
            provider_type: input.providerType,
            api_url: input.apiUrl.trim(),
            api_key: input.apiKey.trim(),
          }),
        )
        await refreshServerSnapshotOnly()
        await refreshSession()
        toast.success(t("botConfig.sourceAdded", { name: created.name }))
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
          return
        }
        throw error
      }
    },
    [botId, refreshServerSnapshotOnly, refreshSession, router, t],
  )

  const removeSource = useCallback(
    async (id: number) => {
      if (botId === null) return
      const existing = serverConfig?.sources.find((source) => source.id === id)
      const removedName = existing?.name ?? t("botSource.supplierSource")

      try {
        await adminRequestForBot<void>(botId, `/bots/${botId}/sources/${id}`, {
          method: "DELETE",
        })
        await refreshServerSnapshotOnly()
        await refreshSession()
        toast.success(t("botConfig.sourceRemoved", { name: removedName }))
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
          return
        }
        toast.error(adminErrorText(error, t))
      }
    },
    [botId, refreshServerSnapshotOnly, refreshSession, router, serverConfig?.sources, t],
  )

  const testSource = useCallback(
    async (sourceId: number) => {
      if (botId === null) {
        toast.error(t("api.botRequired"))
        return
      }

      setTestingSourceId(sourceId)
      try {
        const updatedSource = await adminRequestForBot<SupplierSourceItem>(
          botId,
          `/bots/${botId}/sources/${sourceId}/test`,
          { method: "POST" },
        )
        setServerConfig((prev) =>
          prev
            ? {
                ...prev,
                sources: prev.sources.map((src) =>
                  src.id === updatedSource.id ? updatedSource : src,
                ),
              }
            : prev,
        )
        toast.success(
          t("botConfig.sourceTested", {
            name: updatedSource.name,
            balance: formatPrice(updatedSource.balance_vnd),
          }),
        )
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
          return
        }
        toast.error(adminErrorText(error, t))
        await refreshServerSnapshotOnly().catch(() => undefined)
      } finally {
        setTestingSourceId(null)
      }
    },
    [botId, formatPrice, refreshServerSnapshotOnly, router, t],
  )

  const syncSource = useCallback(
    async (sourceId: number): Promise<SupplierSyncResult | null> => {
      if (botId === null) {
        toast.error(t("api.botRequired"))
        return null
      }

      setSyncingSourceId(sourceId)
      try {
        const result = await adminRequestForBot<SupplierSyncResult>(
          botId,
          `/bots/${botId}/sources/${sourceId}/sync`,
          { method: "POST" },
        )
        setServerConfig((prev) =>
          prev
            ? {
                ...prev,
                sources: prev.sources.map((src) =>
                  src.id === result.source.id ? result.source : src,
                ),
              }
            : prev,
        )
        await Promise.all([refreshServerSnapshotOnly(), refreshSession()])
        invalidatePaginatedScope(botId)
        toast.success(
          t("botConfig.sourceSynced", {
            name: result.source.name,
            created: result.created,
            updated: result.updated,
            outOfStock: result.out_of_stock,
            total: result.total_remote,
          }),
        )
        return result
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
          return null
        }
        toast.error(adminErrorText(error, t))
        await refreshServerSnapshotOnly().catch(() => undefined)
        return null
      } finally {
        setSyncingSourceId(null)
      }
    },
    [botId, refreshServerSnapshotOnly, refreshSession, router, t],
  )

  const loadGroupingPreset = useCallback(async (): Promise<CategoryGroupingConfig> => {
    if (botId === null) {
      throw new Error("No active bot selected")
    }
    try {
      return await adminRequestForBot<CategoryGroupingConfig>(
        botId,
        `/bots/${botId}/sources/grouping-preset`,
      )
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 401) {
        router.replace("/login")
      }
      throw error
    }
  }, [botId, router])

  const previewSourceGrouping = useCallback(
    async (
      sourceId: number,
      config: CategoryGroupingConfig,
    ): Promise<GroupingPreviewResponse> => {
      if (botId === null) {
        throw new Error("No active bot selected")
      }
      try {
        return await adminRequestForBot<GroupingPreviewResponse>(
          botId,
          `/bots/${botId}/sources/${sourceId}/grouping/preview`,
          jsonRequest("POST", config),
        )
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
        }
        throw error
      }
    },
    [botId, router],
  )

  const applySourceGrouping = useCallback(
    async (
      sourceId: number,
      config: CategoryGroupingConfig,
    ): Promise<GroupingApplyResponse | null> => {
      if (botId === null) {
        toast.error(t("api.botRequired"))
        return null
      }
      try {
        const result = await adminRequestForBot<GroupingApplyResponse>(
          botId,
          `/bots/${botId}/sources/${sourceId}/grouping/apply`,
          jsonRequest("POST", config),
        )
        setServerConfig((prev) =>
          prev
            ? {
                ...prev,
                sources: prev.sources.map((src) =>
                  src.id === result.source.id ? result.source : src,
                ),
              }
            : prev,
        )
        invalidatePaginatedScope(botId)
        await Promise.all([refreshServerSnapshotOnly(), refreshSession()])
        toast.success(
          t("groupingSheet.appliedToast", {
            moved: result.moved_count,
            categories: result.categories_created,
          }),
        )
        return result
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 401) {
          router.replace("/login")
          return null
        }
        toast.error(adminErrorText(error, t))
        return null
      }
    },
    [botId, refreshServerSnapshotOnly, refreshSession, router, t],
  )

  const resetDefaults = useCallback(async () => {
    if (botId === null) return

    setResetting(true)
    try {
      const updated = await adminRequestForBot<BotConfigResponse>(
        botId,
        `/bots/${botId}/config/reset`,
        { method: "POST" },
      )
      applyFullResponse(updated)
      invalidatePaginatedScope(botId)
      await refreshSession()
      toast.success(t("botConfig.resetSuccess"))
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 401) {
        router.replace("/login")
        return
      }
      toast.error(adminErrorText(error, t))
    } finally {
      setResetting(false)
    }
  }, [applyFullResponse, botId, refreshSession, router, t])

  const activateBot = useCallback(async () => {
    if (botId === null) return

    setActivating(true)
    try {
      const updated = await adminRequestForBot<BotConfigResponse>(
        botId,
        `/bots/${botId}/activate`,
        { method: "POST" },
      )
      setServerConfig(updated)
      await refreshSession()
      toast.success(t("setup.activatedToast"))
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 401) {
        router.replace("/login")
        return
      }
      toast.error(adminErrorText(error, t))
    } finally {
      setActivating(false)
    }
  }, [botId, refreshSession, router, t])

  const telegramVerification: TelegramVerificationState = useMemo(() => {
    if (verificationFailed) return "invalid"
    if (state.pendingBotToken.trim()) return "unverified"
    if (serverConfig?.is_verified) return "verified"
    return "unverified"
  }, [serverConfig?.is_verified, state.pendingBotToken, verificationFailed])

  const value = useMemo<BotConfigContextValue>(
    () => ({
      botId,
      savedBanner: serverConfig?.settings.banner_data_url ?? null,
      botName: serverConfig?.name ?? "",
      botSlug: serverConfig?.slug ?? "",
      botStatus: serverConfig?.status ?? "draft",
      hasToken: serverConfig?.has_token ?? false,
      tokenMasked: serverConfig?.token_masked ?? null,
      isVerified: serverConfig?.is_verified ?? false,
      telegramUsername: serverConfig?.telegram_username ?? null,
      telegramVerification,
      sources: serverConfig?.sources ?? [],
      setup: serverConfig?.setup ?? null,
      state,
      loading,
      loadError,
      saving,
      verifying,
      resetting,
      activating,
      testingSourceId,
      syncingSourceId,
      isDirty,
      reload,
      updateField,
      updateTemplate,
      resetTemplates,
      addSource,
      removeSource,
      testSource,
      syncSource,
      loadGroupingPreset,
      previewSourceGrouping,
      applySourceGrouping,
      testTelegramConnection,
      saveConfig,
      resetDefaults,
      activateBot,
    }),
    [
      botId,
      serverConfig,
      telegramVerification,
      state,
      loading,
      loadError,
      saving,
      verifying,
      resetting,
      activating,
      testingSourceId,
      syncingSourceId,
      isDirty,
      reload,
      updateField,
      updateTemplate,
      resetTemplates,
      addSource,
      removeSource,
      testSource,
      syncSource,
      loadGroupingPreset,
      previewSourceGrouping,
      applySourceGrouping,
      testTelegramConnection,
      saveConfig,
      resetDefaults,
      activateBot,
    ],
  )

  return <BotConfigContext.Provider value={value}>{children}</BotConfigContext.Provider>
}

export function useBotConfig(): BotConfigContextValue {
  const context = useContext(BotConfigContext)
  if (!context) {
    throw new Error("useBotConfig must be used within a BotConfigProvider")
  }
  return context
}

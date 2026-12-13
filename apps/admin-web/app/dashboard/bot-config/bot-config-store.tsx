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
import { toast } from "sonner"

import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import { localeTag } from "@/lib/i18n/locale"

export type SupplierSource = {
  id: string
  name: string
  apiUrl: string
  apiKey: string
  status: "connected" | "syncing"
  balanceVnd: number
  catalogCount: number
  lastSyncedAt: string
}

export type ActivationChannel = "email" | "phone" | "custom"

export type CompletionTemplatePair = {
  vi: string
  en: string
}

export type BaseCurrencyMode = "locale_default" | "usd_only"

export type TelegramVerificationState = "unverified" | "verified" | "invalid"

export type BotConfigState = {
  botToken: string
  ownerTelegramUserId: string
  markupPercent: string
  telegramVerified: TelegramVerificationState
  sources: SupplierSource[]
  channelLink: string
  topicId: string
  chatIdOrUsername: string
  syncSourceNotifications: boolean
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

export const DEFAULT_BOT_CONFIG: BotConfigState = {
  botToken: "",
  ownerTelegramUserId: "",
  markupPercent: "",
  telegramVerified: "unverified",
  sources: [],
  channelLink: "",
  topicId: "",
  chatIdOrUsername: "",
  syncSourceNotifications: true,
  requireChannelJoin: false,
  restockNotifications: false,
  broadcastMirroring: false,
  ownerOrderAlerts: true,
  showApiKeyButton: true,
  baseCurrency: "locale_default",
  shopName: "My TeleBot Shop",
  bannerDataUrl: null,
  bannerFileName: null,
  telegramSupport: "@support_shop",
  zaloSupport: "",
  tagline: "Premium digital accounts & instant activation",
  customSupportMessage: "",
  completionTemplates: DEFAULT_COMPLETION_TEMPLATES,
}

const LEGACY_STORAGE_KEY = "telebot_bot_config_v1"
const STORAGE_KEY_PREFIX = "telebot_bot_config_v2"
const TELEGRAM_TOKEN_REGEX = /^\d+:[A-Za-z0-9_-]{20,}$/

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

function cloneDefaultConfig(): BotConfigState {
  return {
    ...DEFAULT_BOT_CONFIG,
    sources: [],
    completionTemplates: {
      email: { ...DEFAULT_COMPLETION_TEMPLATES.email },
      phone: { ...DEFAULT_COMPLETION_TEMPLATES.phone },
      custom: { ...DEFAULT_COMPLETION_TEMPLATES.custom },
    },
  }
}

function mergeStoredConfig(raw: unknown): BotConfigState {
  const base = cloneDefaultConfig()
  if (typeof raw !== "object" || raw === null) return base

  const record = raw as Partial<BotConfigState>
  const templates = record.completionTemplates

  return {
    ...base,
    ...record,
    sources: Array.isArray(record.sources)
      ? record.sources.map((source) => ({
          ...source,
          status: "connected" as const,
        }))
      : base.sources,
    completionTemplates: {
      email: {
        vi: templates?.email?.vi ?? base.completionTemplates.email.vi,
        en: templates?.email?.en ?? base.completionTemplates.email.en,
      },
      phone: {
        vi: templates?.phone?.vi ?? base.completionTemplates.phone.vi,
        en: templates?.phone?.en ?? base.completionTemplates.phone.en,
      },
      custom: {
        vi: templates?.custom?.vi ?? base.completionTemplates.custom.vi,
        en: templates?.custom?.en ?? base.completionTemplates.custom.en,
      },
    },
  }
}

function withoutCredentials(config: BotConfigState): BotConfigState {
  return {
    ...config,
    botToken: "",
    telegramVerified: "unverified",
    sources: config.sources.map((source) => ({ ...source, apiKey: "" })),
  }
}

function readStoredConfig(storageKey: string): BotConfigState {
  try {
    window.localStorage.removeItem(LEGACY_STORAGE_KEY)
    const raw = window.localStorage.getItem(storageKey)
    if (!raw) return cloneDefaultConfig()
    const config = withoutCredentials(mergeStoredConfig(JSON.parse(raw)))
    window.localStorage.setItem(storageKey, JSON.stringify(config))
    return config
  } catch {
    try {
      window.localStorage.removeItem(storageKey)
    } catch {
      // Ignore private browsing storage errors.
    }
    return cloneDefaultConfig()
  }
}

function writeStoredConfig(storageKey: string, config: BotConfigState): void {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(withoutCredentials(config)))
  } catch {
    // Ignore storage quota or private browsing errors in frontend preview.
  }
}

function createSourceId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID()
  }
  return `src_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

type BotConfigContextValue = {
  state: BotConfigState
  hydrated: boolean
  isDirty: boolean
  updateField: <K extends keyof BotConfigState>(key: K, value: BotConfigState[K]) => void
  updateTemplate: (channel: ActivationChannel, lang: "vi" | "en", value: string) => void
  resetTemplates: () => void
  addSource: (input: { name: string; apiUrl: string; apiKey: string }) => void
  syncSource: (id: string) => void
  removeSource: (id: string) => void
  testTelegramConnection: () => void
  saveConfig: () => void
  resetDefaults: () => void
}

const BotConfigContext = createContext<BotConfigContextValue | null>(null)

export function BotConfigProvider({ children }: { children: ReactNode }) {
  const { user, activeBotId } = useAdminSession()
  const storageKey = `${STORAGE_KEY_PREFIX}:${user.id}:${activeBotId ?? "none"}`

  return (
    <ScopedBotConfigProvider key={storageKey} storageKey={storageKey}>
      {children}
    </ScopedBotConfigProvider>
  )
}

function ScopedBotConfigProvider({
  children,
  storageKey,
}: {
  children: ReactNode
  storageKey: string
}) {
  const { locale, t } = useLocale()
  const [state, setState] = useState<BotConfigState>(() => cloneDefaultConfig())
  const [savedJson, setSavedJson] = useState<string>(() => JSON.stringify(cloneDefaultConfig()))
  const [hydrated, setHydrated] = useState(false)
  const syncTimersRef = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map())

  useEffect(() => {
    const timers = syncTimersRef.current
    const frameId = window.requestAnimationFrame(() => {
      const loaded = readStoredConfig(storageKey)
      setState(loaded)
      setSavedJson(JSON.stringify(loaded))
      setHydrated(true)
    })

    return () => {
      window.cancelAnimationFrame(frameId)
      timers.forEach((timer) => clearTimeout(timer))
      timers.clear()
    }
  }, [storageKey])

  const isDirty = useMemo(() => JSON.stringify(state) !== savedJson, [state, savedJson])

  const updateField = useCallback(
    <K extends keyof BotConfigState>(key: K, value: BotConfigState[K]) => {
      setState((prev) => ({
        ...prev,
        [key]: value,
        ...(key === "botToken" ? { telegramVerified: "unverified" as const } : {}),
      }))
    },
    []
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
    []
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

  const addSource = useCallback((input: { name: string; apiUrl: string; apiKey: string }) => {
    const newSource: SupplierSource = {
      id: createSourceId(),
      name: input.name.trim(),
      apiUrl: input.apiUrl.trim(),
      apiKey: input.apiKey.trim(),
      status: "connected",
      balanceVnd: 1_250_000,
      catalogCount: 24,
      lastSyncedAt: "Just now",
    }

    setState((prev) => ({
      ...prev,
      sources: [...prev.sources, newSource],
    }))
    toast.success(t("botConfig.sourceAdded", { name: newSource.name }))
  }, [t])

  const syncSource = useCallback((id: string) => {
    const existingTimer = syncTimersRef.current.get(id)
    if (existingTimer) {
      clearTimeout(existingTimer)
    }

    let sourceName = t("botSource.supplierSource")
    setState((prev) => ({
      ...prev,
      sources: prev.sources.map((source) => {
        if (source.id !== id) return source
        sourceName = source.name
        return { ...source, status: "syncing" }
      }),
    }))

    const timer = setTimeout(() => {
      syncTimersRef.current.delete(id)
      const nowTime = new Date().toLocaleTimeString(localeTag(locale), {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      })

      setState((prev) => ({
        ...prev,
        sources: prev.sources.map((source) =>
          source.id === id ? { ...source, status: "connected", lastSyncedAt: nowTime } : source
        ),
      }))
      toast.success(t("botConfig.syncedSource", { name: sourceName, time: nowTime }))
    }, 450)

    syncTimersRef.current.set(id, timer)
  }, [locale, t])

  const removeSource = useCallback((id: string) => {
    const existingTimer = syncTimersRef.current.get(id)
    if (existingTimer) {
      clearTimeout(existingTimer)
      syncTimersRef.current.delete(id)
    }

    let removedName = t("botSource.supplierSource")
    setState((prev) => ({
      ...prev,
      sources: prev.sources.filter((source) => {
        if (source.id === id) {
          removedName = source.name
          return false
        }
        return true
      }),
    }))
    toast.success(t("botConfig.sourceRemoved", { name: removedName }))
  }, [t])

  const testTelegramConnection = useCallback(() => {
    const trimmed = state.botToken.trim()
    if (TELEGRAM_TOKEN_REGEX.test(trimmed)) {
      setState((prev) => ({ ...prev, telegramVerified: "verified" }))
      toast.success(t("botConfig.tokenVerified"))
      return
    }

    setState((prev) => ({ ...prev, telegramVerified: "invalid" }))
    toast.error(t("botConfig.tokenInvalid"))
  }, [state.botToken, t])

  const saveConfig = useCallback(() => {
    writeStoredConfig(storageKey, state)
    setSavedJson(JSON.stringify(state))
    toast.success(t("botConfig.savedLocally"))
  }, [state, storageKey, t])

  const resetDefaults = useCallback(() => {
    syncTimersRef.current.forEach((timer) => clearTimeout(timer))
    syncTimersRef.current.clear()

    const freshDefaults = cloneDefaultConfig()
    setState(freshDefaults)
    writeStoredConfig(storageKey, freshDefaults)
    setSavedJson(JSON.stringify(freshDefaults))
    toast.success(t("botConfig.resetLocally"))
  }, [storageKey, t])

  const value = useMemo<BotConfigContextValue>(
    () => ({
      state,
      hydrated,
      isDirty,
      updateField,
      updateTemplate,
      resetTemplates,
      addSource,
      syncSource,
      removeSource,
      testTelegramConnection,
      saveConfig,
      resetDefaults,
    }),
    [
      state,
      hydrated,
      isDirty,
      updateField,
      updateTemplate,
      resetTemplates,
      addSource,
      syncSource,
      removeSource,
      testTelegramConnection,
      saveConfig,
      resetDefaults,
    ]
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

"use client"

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react"

import {
  adminRequest,
  getActiveBotHeader,
  jsonRequest,
  setActiveBotHeader,
  type AdminSessionResponse,
  type AdminUser,
  type BotSummary,
} from "@/lib/admin-api"

type AdminSessionContextValue = {
  user: AdminUser
  bots: BotSummary[]
  activeBotId: number | null
  activeBot: BotSummary | null
  switchingBot: boolean
  switchBot: (botId: number) => Promise<void>
  refreshSession: () => Promise<void>
}

const AdminSessionContext = createContext<AdminSessionContextValue | null>(null)

export function AdminSessionProvider({
  initialSession,
  children,
}: {
  initialSession: AdminSessionResponse
  children: ReactNode
}) {
  const [session, setSession] = useState<AdminSessionResponse>(() => {
    setActiveBotHeader(initialSession.active_bot_id)
    return initialSession
  })
  const [switchingBot, setSwitchingBot] = useState(false)

  if (getActiveBotHeader() !== session.active_bot_id) {
    setActiveBotHeader(session.active_bot_id)
  }

  const switchBot = useCallback(async (botId: number) => {
    setSwitchingBot(true)
    try {
      await adminRequest("/session/active-bot", jsonRequest("PUT", { bot_id: botId }))
      setActiveBotHeader(botId)
      setSession((prev) => ({ ...prev, active_bot_id: botId }))
    } finally {
      setSwitchingBot(false)
    }
  }, [])

  const refreshSession = useCallback(async () => {
    const next = await adminRequest<AdminSessionResponse>("/session")
    setActiveBotHeader(next.active_bot_id)
    setSession(next)
  }, [])

  const activeBot = useMemo(
    () => session.bots.find((bot) => bot.id === session.active_bot_id) ?? null,
    [session.bots, session.active_bot_id],
  )

  const value = useMemo<AdminSessionContextValue>(
    () => ({
      user: session.user,
      bots: session.bots,
      activeBotId: session.active_bot_id,
      activeBot,
      switchingBot,
      switchBot,
      refreshSession,
    }),
    [session.user, session.bots, session.active_bot_id, activeBot, switchingBot, switchBot, refreshSession],
  )

  return <AdminSessionContext.Provider value={value}>{children}</AdminSessionContext.Provider>
}

export function useAdminSession(): AdminSessionContextValue {
  const context = useContext(AdminSessionContext)
  if (!context) {
    throw new Error("useAdminSession must be used within AdminSessionProvider")
  }
  return context
}

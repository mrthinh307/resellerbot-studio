"use client"

import { useEffect } from "react"

export function ClearLegacyBotConfigStorage() {
  useEffect(() => {
    try {
      window.localStorage.removeItem("telebot_bot_config_v1")
    } catch {
      // Ignore unavailable browser storage.
    }
  }, [])

  return null
}

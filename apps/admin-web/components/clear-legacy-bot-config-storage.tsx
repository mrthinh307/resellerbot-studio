"use client"

import { useEffect } from "react"

export function ClearLegacyBotConfigStorage() {
  useEffect(() => {
    try {
      window.localStorage.removeItem("telebot_bot_config_v1")
      for (const key of Object.keys(window.localStorage)) {
        if (key.startsWith("telebot_bot_config_v2:")) {
          window.localStorage.removeItem(key)
        }
      }
    } catch {
      // Ignore unavailable browser storage.
    }
  }, [])

  return null
}

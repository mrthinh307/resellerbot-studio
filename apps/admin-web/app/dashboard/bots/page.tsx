import type { Metadata } from "next"

import { BotManager } from "./bot-manager"

export const metadata: Metadata = { title: "My Bots | TeleBot Studio" }

export default function BotsPage() {
  return <BotManager />
}

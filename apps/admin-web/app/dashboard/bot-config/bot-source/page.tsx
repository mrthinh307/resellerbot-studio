import type { Metadata } from "next"

import { BotSourceForm } from "./bot-source-form"

export const metadata: Metadata = {
  title: "Bot & Source | Bot Config | ResellerBot Studio",
}

export default function BotSourcePage() {
  return <BotSourceForm />
}

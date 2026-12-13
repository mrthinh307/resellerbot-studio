import type { ReactNode } from "react"

import { BotConfigHeader } from "./bot-config-header"
import { BotConfigProvider } from "./bot-config-store"

export default function BotConfigLayout({ children }: { children: ReactNode }) {
  return (
    <BotConfigProvider>
      <div className="flex flex-col gap-6 px-4 py-4 md:py-6 lg:px-6">
        <BotConfigHeader />
        {children}
      </div>
    </BotConfigProvider>
  )
}

"use client"

import { useState } from "react"
import { Menu } from "@base-ui/react/menu"
import Link from "next/link"
import { BotIcon, CheckIcon, ChevronsUpDownIcon, PlusIcon, SearchIcon } from "lucide-react"
import { toast } from "sonner"

import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"
import { Input } from "@/components/ui/input"
import { botsPath } from "@/lib/admin-navigation"
import { cn } from "@/lib/utils"

function statusDotClass(status: string): string {
  if (status === "active") return "bg-emerald-500"
  if (status === "paused") return "bg-amber-500"
  if (status === "error") return "bg-destructive"
  return "bg-muted-foreground/60"
}

export function BotSwitcher() {
  const { t } = useLocale()
  const { isMobile, setOpenMobile } = useSidebar()
  const { bots, activeBot, activeBotId, switchingBot, switchBot } = useAdminSession()

  const [query, setQuery] = useState("")
  const filteredBots = bots.filter((bot) =>
    [bot.name, "@" + (bot.telegram_username ?? ""), bot.slug]
      .join(" ")
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  )

  async function handleSelect(botId: number, name: string) {
    if (botId === activeBotId || switchingBot) return
    if (!window.dispatchEvent(new Event("admin:before-bot-switch", { cancelable: true }))) return
    try {
      await switchBot(botId)
      if (isMobile) setOpenMobile(false)
      toast.success(t("botSwitcher.switched", { name }))
    } catch {
      toast.error(t("botSwitcher.switchFailed"))
    }
  }

  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <Menu.FilterProvider filter={null} value={query} onValueChange={setQuery}>
          <DropdownMenu>
            <DropdownMenuTrigger
              render={
                <SidebarMenuButton
                  size="lg"
                  aria-label={t("botSwitcher.label") + ": " + (activeBot?.name ?? t("botSwitcher.noBots"))}
                  tooltip={activeBot ? activeBot.name : t("botSwitcher.noBots")}
                  className="border border-sidebar-border bg-sidebar-accent/40 aria-expanded:bg-sidebar-accent"
                />
              }
            >
              <div className="flex aspect-square size-8 items-center justify-center rounded-lg bg-muted text-foreground">
                <BotIcon className="size-4" />
              </div>
              <div className="grid flex-1 text-left text-sm leading-tight">
                <span className="truncate font-medium">
                  {activeBot ? activeBot.name : t("botSwitcher.noBots")}
                </span>
                <span className="truncate text-xs text-muted-foreground">
                  {activeBot
                    ? activeBot.telegram_username
                      ? `@${activeBot.telegram_username}`
                      : activeBot.slug
                    : t("botSwitcher.createFirst")}
                </span>
              </div>
              <ChevronsUpDownIcon className="ml-auto size-4 text-muted-foreground" />
            </DropdownMenuTrigger>
            <DropdownMenuContent
              className="min-w-60 max-w-[calc(100vw-2rem)]"
              side={isMobile ? "bottom" : "right"}
              align="start"
              sideOffset={4}
            >
              <DropdownMenuGroup>
                <DropdownMenuLabel className="text-xs text-muted-foreground">
                  {t("botSwitcher.label")}
                </DropdownMenuLabel>
                <div className="relative mx-1 mb-2">
                  <SearchIcon aria-hidden="true" className="pointer-events-none absolute top-2 left-2 size-4 text-muted-foreground" />
                  <Menu.Input
                    aria-label={t("botSwitcher.search")}
                    placeholder={t("botSwitcher.searchPlaceholder")}
                    render={<Input className="pl-8" />}
                  />
                </div>
                <Menu.List>
                  {filteredBots.length === 0 ? (
                    <DropdownMenuItem disabled>
                      {t(bots.length === 0 ? "botSwitcher.noBots" : "botSwitcher.noMatches")}
                    </DropdownMenuItem>
                  ) : (
                    filteredBots.map((bot) => (
                      <DropdownMenuItem
                        key={bot.id}
                        disabled={switchingBot}
                        onClick={() => handleSelect(bot.id, bot.name)}
                        className="gap-2"
                      >
                        <span
                          className={cn("size-2 shrink-0 rounded-full", statusDotClass(bot.status))}
                          aria-hidden="true"
                        />
                        <div className="grid min-w-0 flex-1 leading-tight">
                          <span className="truncate font-medium">{bot.name}</span>
                          <span className="truncate text-xs text-muted-foreground">
                            {bot.telegram_username ? `@${bot.telegram_username}` : bot.slug}
                          </span>
                        </div>
                        {bot.id === activeBotId && <CheckIcon className="ml-auto size-4" />}
                      </DropdownMenuItem>
                    ))
                  )}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    render={<Link href={botsPath} />}
                    onClick={() => {
                      if (isMobile) setOpenMobile(false)
                    }}
                  >
                    <PlusIcon className="size-4" />
                    {t("botSwitcher.manageBots")}
                  </DropdownMenuItem>
                </Menu.List>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        </Menu.FilterProvider>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}

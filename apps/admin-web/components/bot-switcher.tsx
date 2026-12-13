"use client"

import Link from "next/link"
import { BotIcon, CheckIcon, ChevronsUpDownIcon, PlusIcon } from "lucide-react"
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

  async function handleSelect(botId: number, name: string) {
    if (botId === activeBotId || switchingBot) return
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
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <SidebarMenuButton
                size="lg"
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
            className="min-w-60"
            side={isMobile ? "bottom" : "right"}
            align="start"
            sideOffset={4}
          >
            <DropdownMenuGroup>
              <DropdownMenuLabel className="text-xs text-muted-foreground">
                {t("botSwitcher.label")}
              </DropdownMenuLabel>
              {bots.length === 0 ? (
                <DropdownMenuItem disabled>{t("botSwitcher.noBots")}</DropdownMenuItem>
              ) : (
                bots.map((bot) => (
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
            </DropdownMenuGroup>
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
          </DropdownMenuContent>
        </DropdownMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}

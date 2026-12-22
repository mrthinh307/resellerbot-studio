"use client"

import { useState, type ComponentProps } from "react"
import Link from "next/link"
import {
  BotIcon,
  Building2Icon,
  CircleHelpIcon,
  ClipboardListIcon,
  DatabaseIcon,
  FileChartColumnIcon,
  FileIcon,
  FolderIcon,
  KeyRoundIcon,
  LayoutDashboardIcon,
  ListChecksIcon,
  PackageIcon,
  SearchIcon,
  SendIcon,
  Settings2Icon,
  WalletIcon,
} from "lucide-react"

import { useAdminSession } from "@/components/admin-session-provider"
import { BotSwitcher } from "@/components/bot-switcher"
import { useLocale } from "@/components/locale-provider"
import { NavDocuments } from "@/components/nav-documents"
import { NavMain } from "@/components/nav-main"
import { NavSecondary } from "@/components/nav-secondary"
import { NavUser } from "@/components/nav-user"
import { SettingsDialog } from "@/components/settings-dialog"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar"
import {
  bankingPath,
  botSourcePath,
  botsPath,
  categoryPath,
  customersPath,
  inventoryPath,
  menuPath,
  ordersPath,
  productPath,
  setupPath,
  shopContentPath,
  tenantsPath,
} from "@/lib/admin-navigation"

function getNavigation(
  t: ReturnType<typeof useLocale>["t"],
  isSuperAdmin: boolean,
  setupBadge: string | undefined,
  setupComplete: boolean,
  onOpenSettings: () => void,
) {
  const navMain = [
    {
      id: "dashboard",
      title: t("nav.dashboard"),
      url: "/dashboard",
      icon: <LayoutDashboardIcon />,
    },
    {
      id: "setup-guide",
      title: t("nav.setupGuide"),
      url: setupPath,
      icon: <ListChecksIcon />,
      badge: setupBadge,
      badgeComplete: setupComplete,
    },
    {
      id: "bots",
      title: t("nav.bots"),
      url: botsPath,
      icon: <BotIcon />,
    },
    {
      id: "bot-config",
      title: t("nav.botConfig"),
      url: botSourcePath,
      icon: <Settings2Icon />,
      items: [
        { title: t("nav.botSource"), url: botSourcePath },
        { title: t("nav.shopContent"), url: shopContentPath },
        { title: t("nav.menu"), url: menuPath },
        { title: t("nav.banking"), url: bankingPath },
      ],
    },
    {
      id: "categories",
      title: t("nav.categories"),
      url: categoryPath,
      icon: <FolderIcon />,
    },
    {
      id: "products",
      title: t("nav.products"),
      url: productPath,
      icon: <PackageIcon />,
    },
    {
      id: "orders",
      title: t("nav.orders"),
      url: ordersPath,
      icon: <ClipboardListIcon />,
    },
    {
      id: "customers",
      title: t("nav.customers"),
      url: customersPath,
      icon: <WalletIcon />,
    },
    {
      id: "inventory",
      title: t("nav.inventory"),
      url: inventoryPath,
      icon: <KeyRoundIcon />,
    },
    ...(isSuperAdmin
      ? [
          {
            id: "tenants",
            title: t("nav.tenants"),
            url: tenantsPath,
            icon: <Building2Icon />,
          },
        ]
      : []),
  ]

  return {
    navMain,
    navSecondary: [
      {
        id: "settings",
        title: t("nav.settings"),
        onClick: onOpenSettings,
        icon: <Settings2Icon />,
      },
      {
        id: "help",
        title: t("nav.getHelp"),
        url: "#",
        icon: <CircleHelpIcon />,
      },
      {
        id: "search",
        title: t("nav.search"),
        url: "#",
        icon: <SearchIcon />,
      },
    ],
    documents: [
      {
        id: "data-library",
        name: t("nav.dataLibrary"),
        url: "#",
        icon: <DatabaseIcon />,
      },
      {
        id: "reports",
        name: t("nav.reports"),
        url: "#",
        icon: <FileChartColumnIcon />,
      },
      {
        id: "word-assistant",
        name: t("nav.wordAssistant"),
        url: "#",
        icon: <FileIcon />,
      },
    ],
  }
}

export function AppSidebar({ ...props }: ComponentProps<typeof Sidebar>) {
  const { t } = useLocale()
  const { user, activeBot } = useAdminSession()
  const { isMobile, setOpenMobile } = useSidebar()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const setupBadge =
    activeBot && activeBot.setup_total_steps > 0
      ? `${activeBot.setup_completed_steps}/${activeBot.setup_total_steps}`
      : undefined
  const setupComplete = Boolean(
    activeBot &&
      activeBot.setup_total_steps > 0 &&
      activeBot.setup_completed_steps >= activeBot.setup_total_steps,
  )
  const data = getNavigation(t, user.role === "super_admin", setupBadge, setupComplete, () => {
    if (isMobile) setOpenMobile(false)
    setSettingsOpen(true)
  })
  return (
    <>
      <Sidebar collapsible="icon" {...props}>
        <SidebarHeader className="gap-2">
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                size="lg"
                tooltip={t("brand.store")}
                render={<Link href="/dashboard" />}
              >
                <div className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                  <SendIcon className="size-4" />
                </div>
                <div className="grid flex-1 text-left text-sm leading-tight">
                  <span className="truncate font-semibold">{t("brand.store")}</span>
                  <span className="truncate text-xs text-muted-foreground">{t("brand.portal")}</span>
                </div>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
          <BotSwitcher />
        </SidebarHeader>
        <SidebarContent>
          <NavMain items={data.navMain} />
          <NavDocuments items={data.documents} />
          <NavSecondary items={data.navSecondary} className="mt-auto" />
        </SidebarContent>
        <SidebarFooter>
          <NavUser />
        </SidebarFooter>
        <SidebarRail />
      </Sidebar>
      <SettingsDialog open={settingsOpen} onOpenChange={setSettingsOpen} />
    </>
  )
}

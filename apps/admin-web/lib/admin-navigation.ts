import {
  BotIcon,
  Building2Icon,
  ClipboardListIcon,
  FolderIcon,
  KeyRoundIcon,
  LandmarkIcon,
  LayoutDashboardIcon,
  ListChecksIcon,
  PackageIcon,
  WalletIcon,
  type LucideIcon,
} from "lucide-react"

import type { MessageKey } from "@/lib/i18n/locale"

export const setupPath = "/dashboard/setup"
export const categoryPath = "/dashboard/categories"
export const productPath = "/dashboard/products"
export const ordersPath = "/dashboard/orders"
export const customersPath = "/dashboard/customers"
export const inventoryPath = "/dashboard/inventory"
export const botsPath = "/dashboard/bots"
export const tenantsPath = "/dashboard/tenants"
export const botConfigPath = "/dashboard/bot-config"
export const botSourcePath = "/dashboard/bot-config/bot-source"
export const shopContentPath = "/dashboard/bot-config/shop-content"
export const menuPath = "/dashboard/bot-config/menu"
export const bankingPath = "/dashboard/bot-config/banking"

export const adminNavigation: Array<{
  href: string
  titleKey: MessageKey
  icon: LucideIcon
}> = [
  { href: "/dashboard", titleKey: "nav.dashboard", icon: LayoutDashboardIcon },
  { href: setupPath, titleKey: "nav.setupGuide", icon: ListChecksIcon },
  { href: botsPath, titleKey: "nav.bots", icon: BotIcon },
  { href: categoryPath, titleKey: "nav.categories", icon: FolderIcon },
  { href: productPath, titleKey: "nav.products", icon: PackageIcon },
  { href: ordersPath, titleKey: "nav.orders", icon: ClipboardListIcon },
  { href: customersPath, titleKey: "nav.customers", icon: WalletIcon },
  { href: inventoryPath, titleKey: "nav.inventory", icon: KeyRoundIcon },
  { href: botConfigPath, titleKey: "nav.botConfig", icon: BotIcon },
  { href: botSourcePath, titleKey: "nav.botSource", icon: BotIcon },
  { href: shopContentPath, titleKey: "nav.shopContent", icon: BotIcon },
  { href: menuPath, titleKey: "nav.menu", icon: BotIcon },
  { href: bankingPath, titleKey: "nav.banking", icon: LandmarkIcon },
  { href: tenantsPath, titleKey: "nav.tenants", icon: Building2Icon },
]

export function getPageBreadcrumb(pathname: string): {
  parent?: { titleKey: MessageKey; href: string }
  titleKey: MessageKey
} {
  if (pathname === botSourcePath) {
    return {
      parent: { titleKey: "nav.botConfig", href: botSourcePath },
      titleKey: "nav.botSource",
    }
  }
  if (pathname === shopContentPath || pathname === menuPath || pathname === bankingPath) {
    return {
      parent: { titleKey: "nav.botConfig", href: botSourcePath },
      titleKey:
        pathname === menuPath
          ? "nav.menu"
          : pathname === bankingPath
            ? "nav.banking"
            : "nav.shopContent",
    }
  }
  if (pathname === botConfigPath) {
    return { titleKey: "nav.botConfig" }
  }
  const match = adminNavigation.find(({ href }) => href === pathname)
  if (match) {
    return { titleKey: match.titleKey }
  }
  return { titleKey: "nav.adminPortal" }
}

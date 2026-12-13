"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"
import { useState } from "react"
import { ChevronRightIcon } from "lucide-react"

import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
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
  SidebarGroup,
  SidebarGroupContent,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  useSidebar,
} from "@/components/ui/sidebar"
import { cn } from "@/lib/utils"

function CollapsibleNavItem({
  item,
  pathname,
  isChildActive,
  isMobile,
  setOpenMobile,
}: {
  item: {
    id: string
    title: string
    url: string
    icon?: React.ReactNode
    items: { title: string; url: string }[]
  }
  pathname: string
  isChildActive: boolean
  isMobile: boolean
  setOpenMobile: (open: boolean) => void
}) {
  const [open, setOpen] = useState(isChildActive)
  const [prevActive, setPrevActive] = useState(isChildActive)

  if (isChildActive !== prevActive) {
    setPrevActive(isChildActive)
    if (isChildActive) setOpen(true)
  }

  return (
    <SidebarMenuItem>
      <Collapsible
        open={open}
        onOpenChange={setOpen}
        className="group/collapsible"
      >
        <CollapsibleTrigger
          render={
            <SidebarMenuButton
              tooltip={item.title}
              isActive={isChildActive}
            />
          }
        >
          {item.icon}
          <span>{item.title}</span>
          <ChevronRightIcon className="ml-auto transition-transform duration-200 group-data-open/collapsible:rotate-90" />
        </CollapsibleTrigger>
        <CollapsibleContent>
          <SidebarMenuSub>
            {item.items.map((sub) => (
              <SidebarMenuSubItem key={sub.url}>
                <SidebarMenuSubButton
                  isActive={pathname === sub.url}
                  onClick={() => {
                    if (isMobile) setOpenMobile(false)
                  }}
                  render={
                    <Link
                      href={sub.url}
                      aria-current={pathname === sub.url ? "page" : undefined}
                    />
                  }
                >
                  <span>{sub.title}</span>
                </SidebarMenuSubButton>
              </SidebarMenuSubItem>
            ))}
          </SidebarMenuSub>
        </CollapsibleContent>
      </Collapsible>
    </SidebarMenuItem>
  )
}

export function NavMain({
  items,
}: {
  items: {
    id: string
    title: string
    url: string
    icon?: React.ReactNode
    badge?: string
    badgeComplete?: boolean
    items?: {
      title: string
      url: string
    }[]
  }[]
}) {
  const pathname = usePathname()
  const { isMobile, state, setOpenMobile } = useSidebar()

  return (
    <SidebarGroup>
      <SidebarGroupContent className="flex flex-col gap-2">
        <SidebarMenu>
          {items.map((item) => {
            if (item.items?.length) {
              const isChildActive =
                item.items.some(
                  (sub) => pathname === sub.url || pathname.startsWith(`${sub.url}/`)
                ) || pathname === item.url

              if (state === "collapsed" && !isMobile) {
                return (
                  <SidebarMenuItem key={item.id}>
                    <DropdownMenu>
                      <DropdownMenuTrigger
                        render={
                          <SidebarMenuButton
                            tooltip={item.title}
                            isActive={isChildActive}
                          />
                        }
                      >
                        {item.icon}
                        <span>{item.title}</span>
                        <ChevronRightIcon className="ml-auto" />
                      </DropdownMenuTrigger>
                      <DropdownMenuContent
                        side="right"
                        align="start"
                        className="w-auto min-w-44"
                      >
                        <DropdownMenuGroup>
                          <DropdownMenuLabel>{item.title}</DropdownMenuLabel>
                        </DropdownMenuGroup>
                        <DropdownMenuSeparator />
                        <DropdownMenuGroup>
                          {item.items.map((sub) => (
                            <DropdownMenuItem
                              key={sub.url}
                              render={
                                <Link
                                  href={sub.url}
                                  aria-current={pathname === sub.url ? "page" : undefined}
                                />
                              }
                            >
                              {sub.title}
                            </DropdownMenuItem>
                          ))}
                        </DropdownMenuGroup>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </SidebarMenuItem>
                )
              }

              return (
                <CollapsibleNavItem
                  key={item.id}
                  item={{ ...item, items: item.items }}
                  pathname={pathname}
                  isChildActive={isChildActive}
                  isMobile={isMobile}
                  setOpenMobile={setOpenMobile}
                />
              )
            }

            if (item.url.startsWith("/")) {
              const active = pathname === item.url
              return (
                <SidebarMenuItem key={item.id}>
                  <SidebarMenuButton
                    tooltip={item.badge ? `${item.title} (${item.badge})` : item.title}
                    isActive={active}
                    className={item.badge ? "pr-12" : undefined}
                    onClick={() => {
                      if (isMobile) setOpenMobile(false)
                    }}
                    render={<Link href={item.url} aria-current={active ? "page" : undefined} />}
                  >
                    {item.icon}
                    <span>{item.title}</span>
                  </SidebarMenuButton>
                  {item.badge ? (
                    <SidebarMenuBadge
                      data-slot="setup-progress-badge"
                      className={cn(
                        "rounded-full px-1.5 text-[11px] font-medium",
                        item.badgeComplete
                          ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400"
                          : "bg-muted text-muted-foreground",
                      )}
                    >
                      {item.badge}
                    </SidebarMenuBadge>
                  ) : null}
                </SidebarMenuItem>
              )
            }
            return (
              <SidebarMenuItem key={item.id}>
                <SidebarMenuButton tooltip={item.title}>
                  {item.icon}
                  <span>{item.title}</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            )
          })}
        </SidebarMenu>
      </SidebarGroupContent>
    </SidebarGroup>
  )
}

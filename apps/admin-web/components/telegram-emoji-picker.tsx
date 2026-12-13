"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import {
  CatIcon,
  ClockIcon,
  FlagIcon,
  HashIcon,
  HeartIcon,
  LightbulbIcon,
  PlaneIcon,
  SearchIcon,
  SmileIcon,
  SparklesIcon,
  TrophyIcon,
  UtensilsIcon,
  type LucideIcon,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import { useLocale } from "@/components/locale-provider"
import { Input } from "@/components/ui/input"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { cn } from "cn"
import type { Locale, MessageKey } from "@/lib/i18n/locale"

type RawEmojiEntry = {
  hexcode: string
  label: string
  unicode: string
  group?: number
  order?: number
  tags?: string[]
}

type EmojiItem = {
  hexcode: string
  label: string
  unicode: string
  group: number
  order: number
  tags: string[]
}

type SectionId =
  | "quick"
  | "recent"
  | "0"
  | "1"
  | "3"
  | "4"
  | "5"
  | "6"
  | "7"
  | "8"
  | "9"

type CategoryMeta = {
  id: SectionId
  titleKey: MessageKey
  icon: LucideIcon
  group?: number
}

type EmojiSection = {
  id: SectionId
  title: string
  items: Array<{
    key: string
    unicode: string
    label: string
  }>
}

const RECENT_STORAGE_KEY = "telebot_recent_emojis"
const MAX_RECENT_EMOJIS = 21

const QUICK_PICKS: ReadonlyArray<{ unicode: string; fallbackLabelKey: MessageKey }> = [
  { unicode: "⚡", fallbackLabelKey: "emoji.highVoltage" },
  { unicode: "🔥", fallbackLabelKey: "emoji.fire" },
  { unicode: "🚀", fallbackLabelKey: "emoji.rocket" },
  { unicode: "🤖", fallbackLabelKey: "emoji.robot" },
  { unicode: "💎", fallbackLabelKey: "emoji.gem" },
  { unicode: "🎯", fallbackLabelKey: "emoji.bullseye" },
  { unicode: "🛒", fallbackLabelKey: "emoji.shoppingCart" },
  { unicode: "📦", fallbackLabelKey: "emoji.package" },
  { unicode: "🔑", fallbackLabelKey: "emoji.key" },
  { unicode: "🎁", fallbackLabelKey: "emoji.gift" },
  { unicode: "💳", fallbackLabelKey: "emoji.creditCard" },
  { unicode: "🛡️", fallbackLabelKey: "emoji.shield" },
  { unicode: "🏎️", fallbackLabelKey: "emoji.racingCar" },
  { unicode: "🏆", fallbackLabelKey: "emoji.trophy" },
  { unicode: "⭐", fallbackLabelKey: "emoji.star" },
  { unicode: "✅", fallbackLabelKey: "emoji.checkMark" },
  { unicode: "🆕", fallbackLabelKey: "emoji.new" },
  { unicode: "💬", fallbackLabelKey: "emoji.speechBalloon" },
  { unicode: "🇻🇳", fallbackLabelKey: "emoji.flagVietnam" },
  { unicode: "🇬🇧", fallbackLabelKey: "emoji.flagUnitedKingdom" },
]

const CATEGORIES: ReadonlyArray<CategoryMeta> = [
  { id: "quick", titleKey: "emoji.quick", icon: SparklesIcon },
  { id: "recent", titleKey: "emoji.recent", icon: ClockIcon },
  { id: "0", titleKey: "emoji.smileys", icon: SmileIcon, group: 0 },
  { id: "1", titleKey: "emoji.people", icon: HeartIcon, group: 1 },
  { id: "3", titleKey: "emoji.animals", icon: CatIcon, group: 3 },
  { id: "4", titleKey: "emoji.food", icon: UtensilsIcon, group: 4 },
  { id: "5", titleKey: "emoji.travel", icon: PlaneIcon, group: 5 },
  { id: "6", titleKey: "emoji.activities", icon: TrophyIcon, group: 6 },
  { id: "7", titleKey: "emoji.objects", icon: LightbulbIcon, group: 7 },
  { id: "8", titleKey: "emoji.symbols", icon: HashIcon, group: 8 },
  { id: "9", titleKey: "emoji.flags", icon: FlagIcon, group: 9 },
]

const cachedEmojiPromises = new Map<Locale, Promise<EmojiItem[]>>()

function loadEmojis(locale: Locale): Promise<EmojiItem[]> {
  let promise = cachedEmojiPromises.get(locale)
  if (!promise) {
    const data = locale === "vi"
      ? import("emojibase-data/vi/compact.json")
      : import("emojibase-data/en/compact.json")
    promise = data.then((mod) => {
      const raw = (mod.default ?? mod) as RawEmojiEntry[]
      return raw
        .filter(
          (entry): entry is RawEmojiEntry & { group: number } =>
            entry.group !== undefined && entry.group !== 2 && Boolean(entry.unicode)
        )
        .map((entry, index) => ({
          hexcode: entry.hexcode,
          label: entry.label,
          unicode: entry.unicode,
          group: entry.group,
          order: entry.order ?? index,
          tags: entry.tags ?? [],
        }))
        .sort((a, b) => a.order - b.order)
    })
    cachedEmojiPromises.set(locale, promise)
  }
  return promise
}

function readRecentEmojis(): string[] {
  if (typeof window === "undefined") return []
  try {
    const raw = window.localStorage.getItem(RECENT_STORAGE_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter((item): item is string => typeof item === "string" && item.length > 0)
      .slice(0, MAX_RECENT_EMOJIS)
  } catch {
    return []
  }
}

function saveRecentEmoji(emoji: string): string[] {
  const current = readRecentEmojis()
  const next = [emoji, ...current.filter((item) => item !== emoji)].slice(0, MAX_RECENT_EMOJIS)
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(next))
    } catch {
      // Ignore storage quota or restricted-context errors.
    }
  }
  return next
}

export function insertEmojiAtSelection(
  currentValue: string,
  input: HTMLInputElement | HTMLTextAreaElement | null,
  emoji: string,
  maxLength?: number
): { nextValue: string; nextCursor: number } {
  const start = input?.selectionStart ?? currentValue.length
  const end = input?.selectionEnd ?? currentValue.length
  const nextValue = currentValue.slice(0, start) + emoji + currentValue.slice(end)
  if (maxLength !== undefined && nextValue.length > maxLength) {
    return { nextValue: currentValue, nextCursor: start }
  }
  return { nextValue, nextCursor: start + emoji.length }
}

export type TelegramEmojiPickerProps = {
  onSelect: (emoji: string) => void
  disabled?: boolean
  label?: string
  closeOnSelect?: boolean
}

export function TelegramEmojiPicker({
  onSelect,
  disabled = false,
  label,
  closeOnSelect = true,
}: TelegramEmojiPickerProps) {
  const { locale, t } = useLocale()
  const triggerLabel = label ?? t("emoji.insert")
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState("")
  const [activeSection, setActiveSection] = useState<SectionId>("quick")
  const [emojis, setEmojis] = useState<EmojiItem[] | null>(null)
  const [loadedLocale, setLoadedLocale] = useState<Locale | null>(null)
  const [loadFailedLocale, setLoadFailedLocale] = useState<Locale | null>(null)
  const [recentEmojis, setRecentEmojis] = useState<string[]>([])

  const scrollContainerRef = useRef<HTMLDivElement | null>(null)
  const sectionRefs = useRef<Map<SectionId, HTMLDivElement>>(new Map())
  const activeEmojis = loadedLocale === locale ? emojis : null
  const loadFailed = loadFailedLocale === locale

  const emojiByUnicode = useMemo(() => {
    const map = new Map<string, EmojiItem>()
    if (!activeEmojis) return map
    for (const item of activeEmojis) {
      map.set(item.unicode, item)
    }
    return map
  }, [activeEmojis])

  const groupedSections = useMemo<EmojiSection[]>(() => {
    const byGroup = new Map<number, EmojiItem[]>()
    if (activeEmojis) {
      for (const item of activeEmojis) {
        const list = byGroup.get(item.group)
        if (list) list.push(item)
        else byGroup.set(item.group, [item])
      }
    }

    return CATEGORIES.flatMap<EmojiSection>((category) => {
      if (category.id === "quick") {
        return [
          {
            id: category.id,
            title: t(category.titleKey),
            items: QUICK_PICKS.map((pick) => ({
              key: `quick-${pick.unicode}`,
              unicode: pick.unicode,
              label: emojiByUnicode.get(pick.unicode)?.label ?? t(pick.fallbackLabelKey),
            })),
          },
        ]
      }

      if (category.id === "recent") {
        if (recentEmojis.length === 0) return []
        return [
          {
            id: category.id,
            title: t(category.titleKey),
            items: recentEmojis.map((unicode) => ({
              key: `recent-${unicode}`,
              unicode,
              label: emojiByUnicode.get(unicode)?.label ?? unicode,
            })),
          },
        ]
      }

      const items = category.group !== undefined ? byGroup.get(category.group) ?? [] : []
      if (items.length === 0) return []
      return [
        {
          id: category.id,
          title: t(category.titleKey),
          items: items.map((item) => ({
            key: item.hexcode,
            unicode: item.unicode,
            label: item.label,
          })),
        },
      ]
    })
  }, [activeEmojis, emojiByUnicode, recentEmojis, t])

  const visibleTabs = useMemo(
    () => CATEGORIES.filter((category) => category.id !== "recent" || recentEmojis.length > 0),
    [recentEmojis.length]
  )

  const trimmedSearch = search.trim().toLowerCase()
  const searchResults = useMemo(() => {
    if (!trimmedSearch || !activeEmojis) return []
    return activeEmojis.filter(
      (item) =>
        item.label.toLowerCase().includes(trimmedSearch) ||
        item.tags.some((tag) => tag.toLowerCase().includes(trimmedSearch))
    )
  }, [activeEmojis, trimmedSearch])

  useEffect(() => {
    if (!open) return
    let active = true
    void loadEmojis(locale)
      .then((loaded) => {
        if (active) {
          setEmojis(loaded)
          setLoadedLocale(locale)
        }
      })
      .catch(() => {
        if (active) setLoadFailedLocale(locale)
      })
    return () => {
      active = false
    }
  }, [open, locale])

  function handleOpenChange(nextOpen: boolean) {
    setOpen(nextOpen)
    if (!nextOpen) return

    setSearch("")
    setActiveSection("quick")
    setRecentEmojis(readRecentEmojis())
    setLoadFailedLocale(null)
  }

  function scrollToSection(id: SectionId) {
    const target = sectionRefs.current.get(id)
    target?.scrollIntoView({ block: "start", behavior: "smooth" })
  }

  function handleTabClick(id: SectionId) {
    setActiveSection(id)
    if (trimmedSearch) {
      setSearch("")
      requestAnimationFrame(() => scrollToSection(id))
      return
    }
    scrollToSection(id)
  }

  function handleGridScroll() {
    const container = scrollContainerRef.current
    if (!container || trimmedSearch) return

    const threshold = container.scrollTop + 12
    let currentId: SectionId = "quick"
    for (const section of groupedSections) {
      const el = sectionRefs.current.get(section.id)
      if (el && el.offsetTop <= threshold) {
        currentId = section.id
      }
    }
    setActiveSection(currentId)
  }

  function handlePickEmoji(unicode: string) {
    setRecentEmojis(saveRecentEmoji(unicode))
    onSelect(unicode)
    if (closeOnSelect) {
      setOpen(false)
    }
  }

  const isLoading = open && activeEmojis === null && !loadFailed

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger
        disabled={disabled}
        render={
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            disabled={disabled}
            aria-label={triggerLabel}
            title={triggerLabel}
          />
        }
      >
        <SmileIcon className="size-4" />
      </PopoverTrigger>
      <PopoverContent className="w-80 overflow-hidden p-0" align="end">
        <div className="border-b p-2">
          <div className="relative">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder={t("emoji.searchPlaceholder")}
              aria-label={t("emoji.searchLabel")}
              className="h-8 pl-8 text-xs"
            />
          </div>
        </div>

        <div
          className="flex items-center justify-between gap-0.5 border-b px-1.5 py-1"
          role="tablist"
          aria-label={t("emoji.categories")}
        >
          {visibleTabs.map((tab) => {
            const Icon = tab.icon
            const isActive = !trimmedSearch && activeSection === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                title={t(tab.titleKey)}
                aria-label={t(tab.titleKey)}
                onClick={() => handleTabClick(tab.id)}
                className={cn(
                  "flex size-6.5 items-center justify-center rounded-md transition-colors",
                  isActive
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:bg-accent/60 hover:text-foreground"
                )}
              >
                <Icon className="size-3.5" />
              </button>
            )
          })}
        </div>

        <div
          ref={scrollContainerRef}
          onScroll={handleGridScroll}
          className="relative max-h-64 overflow-y-auto px-2 pb-2"
        >
          {isLoading ? (
            <div className="py-10 text-center text-xs text-muted-foreground">
              {t("emoji.loading")}
            </div>
          ) : loadFailed ? (
            <div className="py-10 text-center text-xs text-muted-foreground">
              {t("emoji.loadFailed")}
            </div>
          ) : trimmedSearch ? (
            searchResults.length > 0 ? (
              <div className="pt-2">
                <div className="grid grid-cols-7 gap-0.5">
                  {searchResults.map((item) => (
                    <button
                      key={item.hexcode}
                      type="button"
                      title={item.label}
                      aria-label={item.label}
                      onClick={() => handlePickEmoji(item.unicode)}
                      className="flex items-center justify-center rounded-md p-1.5 text-xl leading-none transition-colors hover:bg-accent"
                    >
                      {item.unicode}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="py-10 text-center text-xs text-muted-foreground">
                {t("emoji.noResults")}
              </div>
            )
          ) : (
            groupedSections.map((section) => (
              <div
                key={section.id}
                ref={(el) => {
                  if (el) sectionRefs.current.set(section.id, el)
                  else sectionRefs.current.delete(section.id)
                }}
              >
                <div className="sticky top-0 z-10 bg-popover/95 px-1 py-1.5 text-[11px] font-medium text-muted-foreground backdrop-blur-xs">
                  {section.title}
                </div>
                <div className="grid grid-cols-7 gap-0.5">
                  {section.items.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      title={item.label}
                      aria-label={item.label}
                      onClick={() => handlePickEmoji(item.unicode)}
                      className="flex items-center justify-center rounded-md p-1.5 text-xl leading-none transition-colors hover:bg-accent"
                    >
                      {item.unicode}
                    </button>
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

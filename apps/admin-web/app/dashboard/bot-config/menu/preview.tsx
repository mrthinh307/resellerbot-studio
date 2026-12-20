import { useState } from "react"
import { ArrowUpRight, Bot, CheckCheck, Keyboard, LoaderCircle, X } from "lucide-react"

import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import { localeValues, translate, type Locale } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

import { useBotConfig } from "../bot-config-store"
import { actionName, commandAllowed, type Issue, type LocalText, type MenuButton, type MenuConfig, type MenuKind, type MenuRows } from "./menu"

function VisibleRows({ rows, lang, inline = false, select }: {
  rows: MenuRows
  lang: Locale
  inline?: boolean
  select: (button: MenuButton) => void
}) {
  return rows.map((row, index) => (
    <div className="flex gap-1.5" key={index}>
      {row.map(button => (
        <button type="button" key={button.id} title={button.label[lang]} onClick={() => select(button)}
          className={cn("relative min-h-10 min-w-0 flex-1 cursor-pointer truncate rounded-lg px-2 py-2 text-center text-[13px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-sky-500 pointer-coarse:min-h-11",
            inline ? "bg-slate-700 text-white hover:bg-slate-600" : "bg-white text-slate-900 hover:bg-sky-100 dark:bg-[#2a3b4c] dark:text-slate-50 dark:hover:bg-[#364d63]")}>
          {button.label[lang]}
          {inline && ["core.url", "core.channel"].includes(button.action.type) &&
            <ArrowUpRight className="absolute top-1 right-1 size-3" />}
        </button>
      ))}
    </div>
  ))
}

type View = "start" | "menu" | "commands"

export function TelegramPreview({ config, tab, welcome, actions, issues, error, blocked, retry, lang, setLang }: {
  config: MenuConfig
  issues: Issue[]
  tab: string
  welcome?: LocalText
  actions: string[]
  error: boolean
  blocked: boolean
  retry: () => void
  lang: Locale
  setLang: (value: Locale) => void
}) {
  const { t } = useLocale()
  const { savedBanner, botName, telegramUsername } = useBotConfig()
  const [view, setView] = useState<View>(tab === "commands" ? "commands" : tab === "inline_menu" ? "menu" : "start")
  const [selected, select] = useState<MenuButton | null>(null)

  function visibleRows(kind: MenuKind) {
    if (!config[kind].enabled) return []
    return config[kind].rows.map((row, r) => row.filter((button, c) =>
      button.visible && actions.includes(button.action.type) &&
      !issues.some(issue => issue.code === "unavailable_category" && issue.path.startsWith(`${kind}.rows.${r}.${c}.`))
    )).filter(row => row.length)
  }

  const quick = visibleRows("quick_menu")
  const inline = visibleRows("inline_menu")
  const commands = config.commands.filter(command => command.enabled && commandAllowed(command.name, actions))
  const showInline = inline.length > 0 && (view === "menu" || (view === "start" && config.inline_menu.show_after_welcome))
  const showWelcome = view === "start" || (view === "menu" && !showInline)
  const current = selected && [...(showInline ? inline : []), ...quick].flat().find(button => button === selected)
  const bubble = "w-fit max-w-[94%] rounded-2xl rounded-bl-sm bg-white px-3.5 py-2.5 text-slate-900 dark:bg-[#213449] dark:text-slate-50"
  return (
    <aside className="grid min-w-0 content-start gap-3" data-testid="menu-preview" aria-label={t("menu.preview")}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-semibold">{t("menu.preview")}</h2>
        <div className="flex rounded-lg bg-muted p-1" role="group" aria-label={t("language.label")}>
          {localeValues.map(value => (
            <Button key={value} data-testid={`menu-preview-${value}`} size="sm"
              variant="ghost" className="min-w-10 aria-pressed:bg-background aria-pressed:shadow-sm pointer-coarse:min-h-11"
              aria-pressed={value === lang} onClick={() => setLang(value)}>
              {value.toUpperCase()}
            </Button>
          ))}
        </div>
      </div>
      <div className="overflow-hidden rounded-2xl border border-slate-300 bg-white text-sm text-slate-900 dark:border-slate-700 dark:bg-[#182632] dark:text-slate-100">
        <div className="flex items-center gap-3 px-4 py-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-full bg-sky-700 text-white"><Bot className="size-5" /></span>
          <div className="grid min-w-0 flex-1">
            <strong className="truncate font-semibold">{botName}</strong>
            <span className="truncate text-xs text-sky-800 dark:text-sky-300">{telegramUsername ? "@" + telegramUsername : "Telegram Bot"}</span>
          </div>
          {!welcome && !error && !blocked && <LoaderCircle className="size-4 motion-safe:animate-spin" aria-label={t("menu.previewUpdating")} />}
        </div>
        <div className="flex border-y border-slate-200 px-2 dark:border-slate-700" role="group" aria-label={t("menu.previewSource")}>
          {(["start", "menu", "commands"] as const).map(value => (
            <button type="button" key={value} data-testid={`menu-view-${value}`}
              aria-pressed={view === value}
              onClick={() => { setView(value); select(null) }}
              className="min-h-10 flex-1 cursor-pointer border-b-2 border-transparent px-1 text-[13px] font-medium text-slate-600 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-sky-500 aria-pressed:border-sky-600 aria-pressed:text-sky-800 pointer-coarse:min-h-11 dark:text-slate-300 dark:aria-pressed:border-sky-400 dark:aria-pressed:text-sky-300">
              {value === "commands" ? t("menu.commands") : "/" + value}
            </button>
          ))}
        </div>
        <div className="max-h-[min(52dvh,36rem)] overflow-y-auto overscroll-contain [overflow-wrap:anywhere]">
          {view === "commands" ? (
            <div className="min-h-48 divide-y divide-slate-200 px-4 dark:divide-slate-700">
              {commands.map(command => (
                <div key={command.name} className="flex gap-3 py-3">
                  <span className="min-w-20 font-medium text-sky-800 dark:text-sky-300">/{command.name}</span>
                  <span className="text-[13px]">{command.description[lang]}</span>
                </div>
              ))}
              {!commands.length && <p className="py-4 text-slate-600 dark:text-slate-300">{t("menu.noCommands")}</p>}
            </div>
          ) : (
            <div className="flex min-h-56 flex-col justify-end gap-2 bg-[#dcebf4] p-3.5 dark:bg-[#101d2a]">
              <div className="flex items-end gap-3 self-end rounded-2xl rounded-br-sm bg-sky-700 px-3 py-2 text-white">
                /{view}<CheckCheck aria-hidden className="size-4 text-sky-100" />
              </div>
              {showWelcome && (
                <div className={cn(bubble, "overflow-hidden p-0")}>
                  {savedBanner && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={savedBanner} alt={t("shopContent.bannerPreview")} className="max-h-44 w-full object-contain" />
                  )}
                  <div className="px-3.5 py-2.5 leading-relaxed whitespace-pre-wrap" lang={lang}>
                    {error ? t("menu.previewFailed") : welcome?.[lang] ?? t(blocked ? "menu.issue.too_long" : "menu.previewUpdating")}
                  </div>
                </div>
              )}
              {showInline && (
                <>
                  <p className={bubble}>{translate(lang, "menu.inlinePrompt")}</p>
                  <VisibleRows rows={inline} lang={lang} inline select={select} />
                </>
              )}
            </div>
          )}
          <div className="flex items-center justify-between gap-2 px-3.5 py-3 text-slate-600 dark:text-slate-300">
            {commands.length > 0 && <button type="button" className="cursor-pointer rounded-full bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-800 pointer-coarse:min-h-11"
              onClick={() => { setView(view === "commands" ? "start" : "commands"); select(null) }}>{translate(lang, "menu.commands")}</button>}
            <span className="flex-1">{translate(lang, "menu.message")}</span><Keyboard className="size-5" />
          </div>
          {!!quick.length && view !== "commands" && (
            <div className="grid gap-1.5 bg-slate-200 p-2 dark:bg-[#142230]">
              <VisibleRows rows={quick} lang={lang} select={select} />
            </div>
          )}
        </div>
      </div>
      {error ? <Button variant="outline" onClick={retry}>{t("menu.tryAgain")}</Button>
        : current ? (
          <div role="status" className="flex items-start justify-between gap-2 rounded-lg bg-muted px-3 py-2 text-sm">
            <div className="min-w-0 [overflow-wrap:anywhere]">
              <p className="text-xs text-muted-foreground">{t("menu.sampleAction")}</p>
              <strong className="font-medium">{current.label[lang]}</strong>
              <p className="max-h-36 overflow-auto whitespace-pre-wrap">{current.action.content?.[lang] || current.action.url || actionName(t, current.action.type)}</p>
            </div>
            <Button size="icon" variant="ghost" aria-label={t("common.close")} onClick={() => select(null)}><X /></Button>
          </div>
        ) : (
          <p className="text-xs leading-5 text-muted-foreground">{view === "menu" && !showInline ? t("menu.previewEmpty") :
            view === "commands" || (!quick.length && !showInline) ? t("menu.previewHint") : t("menu.previewInfo")}</p>
        )}
    </aside>
  )
}

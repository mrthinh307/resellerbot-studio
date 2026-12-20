"use client"

import Link from "next/link"
import { useEffect, useMemo, useState } from "react"
import {
  AlertCircle, BookOpenText, Bot, Ellipsis, Eye, Keyboard, Layers, LayoutGrid,
  LoaderCircle, RotateCcw, Save, Send, SquareSlash, Trash2, Undo2,
} from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { AdminApiError, adminErrorText, adminRequestForBot, jsonRequest } from "@/lib/admin-api"
import { botsPath } from "@/lib/admin-navigation"

import { useBotConfig } from "../bot-config-store"
import { MenuConfirmation, type Confirmation } from "./confirm"
import { Commands, Templates, Welcome } from "./content"
import { KeyboardEditor } from "./keyboard"
import { commandAllowed, issueLocation, issueText, normalizeRows, type Issue, type MenuConfig, type MenuSnapshot, type Preview } from "./menu"
import { TelegramPreview } from "./preview"

const tabs = ["templates", "welcome", "quick_menu", "inline_menu", "commands"] as const
const tabIcons = { templates: LayoutGrid, welcome: BookOpenText, quick_menu: Keyboard, inline_menu: Layers, commands: SquareSlash }
type Operation = "save" | "discard" | "publish" | "restore" | "sync" | "recover"
type Data = { snapshot: MenuSnapshot; actions: string[]; templates: MenuConfig[] }

function useLeaveWarning(dirty: boolean) {
  const { t } = useLocale()
  useEffect(() => {
    if (!dirty) return
    function beforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    function warn(event: Event) {
      if (!window.confirm(t("menu.leave"))) {
        event.preventDefault()
        event.stopPropagation()
      }
    }
    function beforeClick(event: MouseEvent) {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
      const link = event.target instanceof Element ? event.target.closest("a") : null
      if (!link || link.target === "_blank" || link.download || link.origin !== location.origin) return
      if (link.pathname !== location.pathname || link.search !== location.search) warn(event)
    }
    function beforeTraverse(event: Event) {
      if ("navigationType" in event && event.navigationType === "traverse" && event.cancelable) warn(event)
    }
    const navigation = (window as Window & { navigation?: EventTarget }).navigation
    navigation?.addEventListener("navigate", beforeTraverse)
    window.addEventListener("beforeunload", beforeUnload)
    window.addEventListener("admin:before-bot-switch", warn)
    document.addEventListener("click", beforeClick, true)
    return () => {
      navigation?.removeEventListener("navigate", beforeTraverse)
      window.removeEventListener("beforeunload", beforeUnload)
      window.removeEventListener("admin:before-bot-switch", warn)
      document.removeEventListener("click", beforeClick, true)
    }
  }, [dirty, t])
}

export default function MenuPage() {
  const { t } = useLocale()
  const { botId, loading, loadError, reload } = useBotConfig()
  const [retry, setRetry] = useState(0)
  const [data, setData] = useState<Data | null>(null)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (!botId) return
    const request = new AbortController()
    const init = { signal: request.signal }
    const path = `/bots/${botId}/menu`
    Promise.all([
      adminRequestForBot<MenuSnapshot>(botId, path, init),
      adminRequestForBot<string[]>(botId, path + "/actions", init),
      adminRequestForBot<MenuConfig[]>(botId, path + "/templates", init),
    ]).then(([snapshot, actions, templates]) => {
      if (!request.signal.aborted) setData({ snapshot, actions, templates })
    }).catch(reason => { if (!request.signal.aborted) setError(reason) })
    return () => request.abort()
  }, [botId, retry])

  function refresh() {
    setData(null)
    setError(null)
    setRetry(retry + 1)
    if (loadError) void reload()
  }

  if (botId === null) {
    return (
      <AdminNotice>
        {t("botConfig.noActiveBot")} <Link href={botsPath} className="underline">{t("bots.goToBots")}</Link>
      </AdminNotice>
    )
  }
  if (error || loadError) {
    return (
      <AdminNotice error>
        <div className="flex flex-wrap items-center justify-between gap-2">
          {loadError || adminErrorText(error, t)}
          <Button variant="outline" onClick={refresh}>{t("common.tryAgain")}</Button>
        </div>
      </AdminNotice>
    )
  }
  if (loading || !data) return (
    <div role="status" className="grid gap-5">
      <span className="sr-only">{t("common.loading")}</span>
      <Skeleton className="h-12 w-60" />
      <Skeleton className="h-10 w-full" />
      <div className="grid gap-6 @4xl/main:grid-cols-[3fr_2fr]">
        <Skeleton className="h-72" /><Skeleton className="h-96" />
      </div>
    </div>
  )
  return <Editor key={botId} botId={botId} initial={data} reload={refresh} />
}

function Editor({ botId, initial, reload }: { botId: number; initial: Data; reload: () => void }) {
  const { t, locale } = useLocale()
  const { botName, botStatus } = useBotConfig()
  const { actions, templates } = initial
  const [snapshot, setSnapshot] = useState(initial.snapshot)
  const [config, setConfig] = useState(snapshot.draft_config ?? snapshot.published_config)
  const [tab, setTab] = useState<string>("templates")
  const [busy, setBusy] = useState<Operation | null>(null)
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null)
  const [conflict, setConflict] = useState(false)
  const [lang, setLang] = useState(locale)
  const [mobilePreview, setMobilePreview] = useState(false)
  const [preview, setPreview] = useState<{
    config: MenuConfig; revision: number; result?: Preview; error?: unknown
  } | null>(null)
  const [previewRetry, setPreviewRetry] = useState(0)
  const path = `/bots/${botId}/menu`
  const { revision, draft_config: draft, published_version: version } = snapshot
  const saved = draft ?? snapshot.published_config
  const dirty = config !== saved && JSON.stringify(config) !== JSON.stringify(saved)
  const current = preview?.config === config && preview.revision === revision ? preview : null
  const unchangedWelcome = preview?.config.welcome === config.welcome && preview.revision === revision
  const localIssues = useMemo(() => {
    const result: Issue[] = []
    for (const language of ["vi", "en"] as const) {
      if ([...config.welcome[language]].length > 4096) {
        result.push({ path: "welcome." + language, code: "too_long" })
      }
      config.commands.forEach((command, index) => {
        if ([...command.description[language]].length > 256) {
          result.push({ path: `commands.${index}.description.${language}`, code: "too_long" })
        }
      })
    }
    return result
  }, [config.welcome, config.commands])
  const issues = localIssues.length ? localIssues : current?.result?.issues ?? (dirty ? [] : snapshot.issues)
  const pending = botStatus === "active" && version > 0 && snapshot.commands_synced_version !== version
  const locked = !!busy || conflict
  const saveBlocked = issues.some(issue => issue.code === "too_long")
  const canPublish = !!draft && !dirty && !locked && !!current?.result && issues.length === 0
  useLeaveWarning(dirty)

  useEffect(() => {
    if (localIssues.length) return
    const request = new AbortController()
    const timer = setTimeout(() => {
      adminRequestForBot<Preview>(botId, path + "/preview", {
        ...jsonRequest("POST", { revision, config }), signal: request.signal,
      }).then(result => {
        if (!request.signal.aborted) setPreview({ config, revision, result })
      }).catch(error => {
        if (request.signal.aborted) return
        if (error instanceof AdminApiError && error.status === 409) setConflict(true)
        else setPreview({ config, revision, error })
      })
    }, 220)
    return () => { clearTimeout(timer); request.abort() }
  }, [botId, config, path, previewRetry, revision, localIssues])

  function retryPreview() {
    setPreview(null)
    setPreviewRetry(value => value + 1)
  }

  function update(next: MenuConfig) {
    setConfig(next)
  }

  async function mutate(operation: Operation) {
    if (busy) return
    setBusy(operation)
    try {
      if (operation === "recover") {
        const latest = await adminRequestForBot<MenuSnapshot>(botId, path)
        setSnapshot(latest)
        setConflict(false)
        retryPreview()
        return
      }
      if (operation === "sync") {
        await adminRequestForBot(botId, `/bots/${botId}/runtime/sync`, jsonRequest("POST"))
        const next = await adminRequestForBot<MenuSnapshot>(botId, path)
        if (next.revision !== revision) {
          setConflict(true)
          return
        }
        setSnapshot(next)
        if (next.commands_synced_version === next.published_version) toast.success(t("menu.synced"))
        else toast.error(t("menu.pending"))
        return
      }
      const method = operation === "save" ? "PUT" : operation === "discard" ? "DELETE" : "POST"
      const suffix = method === "POST" ? operation : "draft"
      const body = operation === "save" ? { revision, config: normalizeRows(config) } : { revision }
      const next = await adminRequestForBot<MenuSnapshot>(botId, path + "/" + suffix, jsonRequest(method, body))
      setSnapshot(next)
      update(next.draft_config ?? next.published_config)
      setPreview(null)
      const success = { save: "menu.saved", discard: "menu.discarded", publish: "menu.live", restore: "menu.restored" } as const
      toast.success(t(success[operation]))
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 409 && operation !== "sync") {
        setConflict(true)
      } else {
        toast.error(adminErrorText(error, t))
        setPreviewRetry(value => value + 1)
      }
    } finally {
      setBusy(null)
    }
  }

  function confirm(operation: "publish" | "restore" | "discard") {
    const publishing = operation === "publish"
    const summary = publishing ? t("menu.counts", {
      quick: visibleButtons(config.quick_menu), inline: visibleButtons(config.inline_menu),
      commands: config.commands.filter(command => command.enabled && commandAllowed(command.name, actions)).length,
    }) : undefined
    setConfirmation({
      action: t(`menu.${operation}`), title: t(`menu.${operation}Title`, { bot: botName }),
      description: publishing && botStatus !== "active" ? t("menu.inactive") : t(`menu.${operation}Hint`),
      summary, destructive: operation === "discard", confirm: () => void mutate(operation),
    })
  }

  function visibleButtons(keyboard: MenuConfig["quick_menu"]) {
    return keyboard.enabled ? keyboard.rows.flat().filter(b => b.visible && actions.includes(b.action.type)).length : 0
  }

  function select(template: MenuConfig) {
    const apply = () => update({ ...template, welcome: config.welcome })
    if (!dirty && !draft && config.template_id === "blank" && !config.quick_menu.rows.length &&
      !config.inline_menu.rows.length && !config.commands.some(command => command.enabled)) return apply()
    setConfirmation({
      action: t("menu.replace"),
      title: t("menu.templateTitle", { name: t(`menu.template.${template.template_id}`) }),
      description: t("menu.templateHint"), confirm: apply,
    })
  }

  function focusIssue(path: string) {
    const [name, index, row, column] = path.split(".")
    setTab(name)
    const target = index === "rows" ? `${name}-${row}-${column}` :
      name === "commands" ? `command-${index}-${path.split(".").at(-1)}` : path.replace(".", "-")
    requestAnimationFrame(() => {
      const element = document.getElementById(target)
      element?.focus({ preventScroll: true })
      element?.scrollIntoView({ block: "center" })
    })
  }

  const content = { config, update, issues }
  const previewPanel = <TelegramPreview key={tab} {...content} tab={tab} actions={actions} lang={lang} setLang={setLang}
    welcome={unchangedWelcome ? preview?.result?.welcome : current?.result?.welcome}
    error={!!current?.error} blocked={!!localIssues.length} retry={retryPreview} />
  const status = busy ? t(busy === "save" ? "menu.savingDraft" : busy === "publish" ? "menu.publishing" : "menu.working")
    : dirty ? t("botConfig.unsaved") : draft ? t("menu.draft") : ""
  return (
    <div className="mx-auto grid w-full min-w-0 max-w-[1440px] gap-5 pb-8">
      <header className="sticky top-0 z-20 -mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-3 border-b bg-background py-3">
        <div className="flex min-w-0 flex-1 basis-52 items-center gap-3">
          <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-sky-100 text-sky-800 dark:bg-sky-400/15 dark:text-sky-300"><Bot className="size-5" /></div>
          <div className="grid min-w-0 gap-0.5">
            <h2 className="truncate text-lg font-semibold tracking-tight" title={botName}>{botName}</h2>
            <div className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground" role="status">
              <span>{version ? t("menu.published", { version }) : t("menu.original")}</span>
              {status && <span className={cn("flex items-center gap-1.5 font-medium", dirty ? "text-amber-800 dark:text-amber-300" : "text-sky-800 dark:text-sky-300")}>
                {busy ? <LoaderCircle className="size-3 motion-safe:animate-spin" /> : <span className="size-1.5 rounded-full bg-current" />}{status}
              </span>}
            </div>
          </div>
        </div>
        <div className="flex w-full min-w-0 items-center gap-1.5 @2xl/main:w-auto">
          <Sheet open={mobilePreview} onOpenChange={setMobilePreview}>
            <SheetTrigger render={<Button data-testid="menu-open-preview" size="icon" variant="outline"
              className="gap-1 pointer-coarse:size-11 @min-[24rem]/main:w-auto @min-[24rem]/main:px-2 @4xl/main:hidden" aria-label={t("menu.preview")} title={t("menu.preview")} />}>
              <Eye /><span className="hidden @min-[24rem]/main:inline">{t("menu.previewShort")}</span>
            </SheetTrigger>
            <SheetContent side="bottom" className="mx-auto max-h-[94dvh] max-w-lg overflow-y-auto rounded-t-2xl p-4 pt-12">
              <SheetTitle className="sr-only">{t("menu.preview")}</SheetTitle>
              {mobilePreview && previewPanel}
            </SheetContent>
          </Sheet>
          {(dirty || draft || snapshot.has_previous) && (
            <DropdownMenu>
              <DropdownMenuTrigger render={<Button data-testid="menu-more" size="icon" variant="ghost"
                className="pointer-coarse:size-11" disabled={locked} aria-label={t("menu.more")} />}><Ellipsis /></DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-auto min-w-48">
                {dirty && <DropdownMenuItem data-testid="menu-revert" onClick={() => setConfirmation({
                  action: t("menu.revert"), description: t("menu.revertHint"), confirm: () => update(saved),
                })}><Undo2 />{t("menu.revert")}</DropdownMenuItem>}
                {snapshot.has_previous && <DropdownMenuItem data-testid="menu-restore" onClick={() => confirm("restore")}><RotateCcw />{t("menu.restore")}</DropdownMenuItem>}
                {draft && <DropdownMenuItem data-testid="menu-discard" variant="destructive" onClick={() => confirm("discard")}><Trash2 />{t("menu.discard")}</DropdownMenuItem>}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          <Button data-testid="menu-save" variant={dirty ? "default" : "outline"} className="ml-auto flex-1 pointer-coarse:h-11 @2xl/main:flex-none" disabled={!dirty || locked || saveBlocked} onClick={() => void mutate("save")}>
            <Save className="hidden @md/main:block" />{t("menu.save")}
          </Button>
          <Button data-testid="menu-publish" disabled={!canPublish} title={dirty ? t("menu.saveFirst") : undefined}
            variant={canPublish ? "default" : "outline"} className="flex-1 pointer-coarse:h-11 @2xl/main:flex-none"
            onClick={() => confirm("publish")}>
            <Send className="hidden @md/main:block" />{t("menu.publish")}
          </Button>
        </div>
      </header>
      {(!busy && !conflict && !issues.length && (dirty || draft)) && (
        <p className="-mt-2 text-sm text-muted-foreground" role="status">
          {dirty ? t("menu.saveFirst") : canPublish ? t("menu.ready") : current?.error ? null : t("menu.previewUpdating")}
        </p>
      )}
      {conflict && (
        <AdminNotice error>
          <p>{t("menu.conflict")}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button variant="outline" disabled={!!busy} onClick={() => { if (!dirty || window.confirm(t("menu.leave"))) reload() }}>{t("menu.reload")}</Button>
            {dirty && <Button disabled={!!busy} onClick={() => setConfirmation({
              action: t("menu.keepLocal"), description: t("menu.keepHint"), confirm: () => void mutate("recover"),
            })}>{t("menu.keepLocal")}</Button>}
          </div>
        </AdminNotice>
      )}
      {pending && (
        <AdminNotice>
          <div className="flex flex-wrap items-center justify-between gap-2">
            {t("menu.pending")}
            <Button data-testid="menu-sync" variant="outline" disabled={locked} onClick={() => void mutate("sync")}>{t("menu.sync")}</Button>
          </div>
        </AdminNotice>
      )}
      {!!current?.error && (
        <AdminNotice error><div className="flex items-center justify-between gap-2">
          {adminErrorText(current.error, t)}
          <Button variant="outline" onClick={retryPreview}>{t("common.tryAgain")}</Button>
        </div></AdminNotice>
      )}
      <div className="grid min-w-0 gap-7 @4xl/main:grid-cols-[minmax(0,1fr)_clamp(19rem,34%,26rem)] @6xl/main:gap-10">
        <div className="min-w-0" inert={locked} aria-busy={!!busy}>
          <Tabs value={tab} onValueChange={value => setTab(String(value))} className="min-w-0 gap-5">
            <TabsList variant="line" aria-label={t("nav.menu")} className="grid w-full grid-cols-5 gap-0 border-b p-0 pb-1 group-data-horizontal/tabs:h-auto @min-[38rem]/main:flex @min-[38rem]/main:justify-start">
              {tabs.map(name => {
                const Icon = tabIcons[name]
                return (
                  <TabsTrigger key={name} value={name} data-testid={`menu-tab-${name}`} aria-label={t(`menu.${name}`)}
                    className="h-auto min-h-12 min-w-0 flex-col gap-1.5 px-0 text-xs text-muted-foreground after:bg-sky-600 data-active:text-sky-800 dark:data-active:text-sky-300 @min-[38rem]/main:flex-1 @min-[38rem]/main:px-1 @5xl/main:flex-auto @5xl/main:flex-row @5xl/main:text-sm">
                    <Icon className="size-4" />
                    <span className="max-w-full whitespace-normal leading-4 @5xl/main:hidden">{t(`menu.short.${name}`)}</span>
                    <span className="hidden @5xl/main:inline">{t(`menu.${name}`)}</span>
                    {issues.some(issue => issue.path.split(".")[0] === name) && <AlertCircle aria-hidden className="absolute top-0 right-0 size-3 text-destructive" />}
                  </TabsTrigger>
                )
              })}
            </TabsList>
            {issues.length > 0 && (
              <div role="alert" className="rounded-xl border border-destructive/40 bg-destructive/5 p-3 text-sm">
                <p className="flex items-center gap-2 font-medium"><AlertCircle className="size-4 shrink-0 text-destructive" />{t("menu.fixCount", { count: issues.length })}</p>
                <ul className="mt-1 max-h-36 overflow-y-auto">
                  {issues.map(issue => (
                    <li key={issue.path + issue.code}>
                      <button className="cursor-pointer py-1 text-left underline underline-offset-4" onClick={() => focusIssue(issue.path)}>
                        {issueLocation(t, config, issue.path)} — {issueText(t, issue)}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <TabsContent value="templates"><Templates config={config} templates={templates} select={select} /></TabsContent>
            <TabsContent value="welcome"><Welcome {...content} /></TabsContent>
            {(["quick_menu", "inline_menu"] as const).map(kind => (
              <TabsContent className="min-w-0" key={kind} value={kind}>
                <KeyboardEditor botId={botId} kind={kind} actions={actions} {...content} />
              </TabsContent>
            ))}
            <TabsContent value="commands"><Commands {...content} actions={actions} /></TabsContent>
          </Tabs>
        </div>
        {!mobilePreview && <div className="sticky top-24 hidden min-w-0 self-start @4xl/main:block">{previewPanel}</div>}
      </div>
      <MenuConfirmation value={confirmation} close={() => setConfirmation(null)} />
    </div>
  )
}

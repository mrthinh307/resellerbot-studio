import Link from "next/link"
import { useRef, useState } from "react"
import { ArrowDown, ArrowUp, Check, ChevronDown, MessageSquareText, PencilLine } from "lucide-react"

import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import { Field, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { shopContentPath } from "@/lib/admin-navigation"
import { localeValues, type Locale } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

import { commandAllowed, issueText, type Issue, type MenuConfig } from "./menu"

export function Templates({ config, templates, select }: {
  config: MenuConfig
  templates: MenuConfig[]
  select: (config: MenuConfig) => void
}) {
  const { t, locale } = useLocale()
  const base = templates.find(item => item.template_id === config.template_id)
  const customized = base && !sameLayout(config, base)
  return (
    <div className="@container">
      <h2 className="text-lg font-semibold tracking-tight">{t("menu.choose")}</h2>
      <p className="mt-1 mb-5 max-w-prose text-sm leading-relaxed text-muted-foreground">{t("menu.templateHint")}</p>
      {customized && (
        <p className="mb-4 flex items-center gap-2 text-sm">
          <PencilLine className="size-4" />
          {t("menu.templateChanged", { name: t(`menu.template.${config.template_id}`) })}
        </p>
      )}
      <div className="grid gap-3 @min-[33rem]:grid-cols-2">
        {templates.map(template => {
          const selected = config.template_id === template.template_id && !customized
          const rows = template.quick_menu.rows
          return (
            <button key={template.template_id}
              data-testid={`menu-template-${template.template_id}`}
              className={cn(
                "group flex min-w-0 cursor-pointer flex-col gap-3 rounded-xl border p-3.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-reduce:transition-none",
                selected ? "border-sky-600 bg-sky-50/60 dark:border-sky-400 dark:bg-sky-400/5" : "hover:border-foreground/40 hover:bg-muted/30"
              )}
              aria-pressed={!!selected}
              onClick={() => { if (!selected) select(template) }}
            >
              <span className="flex w-full items-center justify-between gap-2 font-semibold">
                {t(`menu.template.${template.template_id}`)}
                <span className={cn("flex size-5 items-center justify-center rounded-full border", selected ? "border-sky-700 bg-sky-700 text-white dark:border-sky-400 dark:bg-sky-400 dark:text-slate-950" : "border-foreground/30")}>
                  {selected && <Check className="size-3.5" strokeWidth={3} />}
                </span>
              </span>
              <span className="flex w-full flex-1 flex-col justify-center gap-1 rounded-lg bg-muted/75 p-2 @min-[33rem]:min-h-28">
                {rows.length ? rows.map((row, i) => (
                  <span className="flex gap-1" key={i}>
                    {row.map(button => (
                      <span key={button.id} className="min-w-0 flex-1 truncate rounded-md bg-background px-1 py-1.5 text-center text-xs font-medium">
                        {button.label[locale]}
                      </span>
                    ))}
                  </span>
                )) : (
                  <span className="flex items-center justify-center gap-2 py-3 text-sm text-muted-foreground">
                    <MessageSquareText className="size-4" />{t("menu.blankHint")}
                  </span>
                )}
              </span>
              <span className="text-xs leading-5 text-muted-foreground">
                {t("menu.counts", { quick: rows.flat().length, inline: template.inline_menu.rows.flat().length,
                  commands: template.commands.filter(command => command.enabled).length })}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}

function sameLayout(a: MenuConfig, b: MenuConfig) {
  return JSON.stringify({ ...a, welcome: null }) === JSON.stringify({ ...b, welcome: null })
}

const variables = {
  "{shop_name}": "menu.variableShop",
  "{tagline}": "menu.variableTagline",
  "{first_name}": "menu.variableName",
  "{username}": "menu.variableUsername",
} as const

type ContentProps = {
  config: MenuConfig
  update: (config: MenuConfig) => void
  issues: Issue[]
}

function WelcomeField({ config, update, lang, issues }: ContentProps & { lang: Locale }) {
  const { t } = useLocale()
  const field = useRef<HTMLTextAreaElement>(null)
  const value = config.welcome[lang]
  const issue = issues.find(item => item.path === `welcome.${lang}`)
  function change(text: string) {
    update({ ...config, welcome: { ...config.welcome, [lang]: text } })
  }
  function insert(variable: string) {
    const start = field.current?.selectionStart ?? value.length
    const end = field.current?.selectionEnd ?? value.length
    change(value.slice(0, start) + variable + value.slice(end))
    requestAnimationFrame(() => {
      field.current?.focus()
      field.current?.setSelectionRange(start + variable.length, start + variable.length)
    })
  }
  const errorId = "welcome-error-" + lang
  const length = [...value].length
  return (
    <Field data-invalid={!!issue}>
      <div className="flex items-center justify-between gap-2">
        <FieldLabel htmlFor={`welcome-${lang}`}>{t(lang === "vi" ? "language.vietnamese" : "language.english")}</FieldLabel>
        <span className={cn("text-xs tabular-nums", length > 4096 ? "text-destructive" : "text-muted-foreground")}>{length} / 4096</span>
      </div>
      <Textarea ref={field} id={`welcome-${lang}`} data-testid={`menu-welcome-${lang}`}
        value={value} aria-invalid={!!issue} aria-describedby={issue ? errorId : undefined}
        className="scroll-mt-44"
        onChange={event => change(event.target.value)} />
      {issue && <span id={errorId} className="text-sm text-destructive">{length > 4096 ? t("menu.over", { count: length - 4096 }) : issueText(t, issue)}</span>}
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="mr-1 text-xs text-muted-foreground">{t("menu.variables")}</span>
        {Object.entries(variables).map(([token, name]) => (
          <Button key={token} variant="secondary" size="sm" className="h-8 text-xs pointer-coarse:h-11" title={token} onClick={() => insert(token)}>
            {t(name)}
          </Button>
        ))}
      </div>
    </Field>
  )
}

export function Welcome(props: ContentProps) {
  const { t } = useLocale()
  const { config, update } = props
  return (
    <div className="grid min-w-0 gap-5">
      <div>
        <h2 className="text-lg font-semibold tracking-tight">{t("menu.customWelcome")}</h2>
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
          {t("menu.welcomeHint")} <Link className="text-foreground underline underline-offset-4" href={shopContentPath}>{t("nav.shopContent")}</Link>.
        </p>
      </div>
      <div className="inline-flex w-fit gap-1 rounded-lg bg-muted p-1">
        {(["default", "custom"] as const).map(mode => (
          <Button key={mode} data-testid={`menu-welcome-${mode}`} variant="ghost"
            disabled={mode === "default" && localeValues.some(lang => [...config.welcome[lang]].length > 4096)}
            className="h-9 px-4 aria-pressed:bg-background aria-pressed:shadow-sm pointer-coarse:h-11"
            aria-pressed={config.welcome.mode === mode}
            onClick={() => update({ ...config, welcome: { ...config.welcome, mode } })}>
            {t(`menu.${mode}`)}
          </Button>
        ))}
      </div>
      {config.welcome.mode === "custom" ? localeValues.map(lang => (
        <WelcomeField key={lang} lang={lang} {...props} />
      )) : <p className="text-sm">{t("menu.welcomeDefault")}</p>}
    </div>
  )
}

export function Commands({ config, update, issues, actions }: ContentProps & { actions: string[] }) {
  const { t, locale } = useLocale()
  const { commands } = config
  function change(index: number, command: MenuConfig["commands"][number]) {
    update({ ...config, commands: commands.map((item, i) => i === index ? command : item) })
  }
  function move(index: number, offset: number) {
    const next = commands.slice()
    const [command] = next.splice(index, 1)
    next.splice(index + offset, 0, command)
    update({ ...config, commands: next })
  }
  const [expanded, setExpanded] = useState<string | null>(null)
  const enabled = commands.filter(item => item.enabled && commandAllowed(item.name, actions)).length
  return (
    <>
      <h2 className="text-lg font-semibold tracking-tight">{t("menu.enabledCommands", { count: enabled })}</h2>
      <p className="mt-1 mb-4 max-w-prose leading-relaxed text-muted-foreground">{t("menu.commandsHint")}</p>
      <div className="divide-y border-y">
        {commands.map((command, index) => {
          const unavailable = !commandAllowed(command.name, actions)
          const hasError = issues.some(issue => issue.path.startsWith(`commands.${index}.`))
          const open = expanded === command.name || hasError
          return (
            <div key={command.name} className="py-2">
              <div className="flex items-center gap-1">
                <button type="button" className="flex min-h-12 min-w-0 flex-1 cursor-pointer items-center gap-2 rounded-md px-1 text-left hover:bg-muted focus-visible:outline-ring"
                  aria-expanded={open} aria-controls={`command-${command.name}`} aria-label={t("menu.editDescription", {name: command.name})}
                  onClick={() => setExpanded(expanded === command.name ? null : command.name)}>
                  <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground", !open && "-rotate-90")} />
                  <span className="grid min-w-0 gap-0.5">
                    <span className="font-medium">/{command.name}</span>
                    <span className="truncate text-xs text-muted-foreground">{unavailable ? t("menu.issue.unavailable_action") : command.description[locale]}</span>
                  </span>
                </button>
                {([-1, 1] as const).map(offset => (
                  <Button key={offset} variant="ghost" size="icon" className="pointer-coarse:size-11"
                    disabled={!commands[index + offset]}
                    aria-label={t(offset === -1 ? "menu.moveCommandUp" : "menu.moveCommandDown", { name: command.name })}
                    onClick={() => move(index, offset)}>
                    {offset === -1 ? <ArrowUp /> : <ArrowDown />}
                  </Button>
                ))}
                <label className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center">
                  <Switch checked={command.enabled && !unavailable} disabled={unavailable} aria-label={`/${command.name}`}
                    onCheckedChange={value => change(index, { ...command, enabled: value })} />
                </label>
              </div>
              <div hidden={!open} id={`command-${command.name}`} className="grid gap-3 px-1 pt-2 pb-3 @lg/main:grid-cols-2">
                {localeValues.map(lang => {
                  const issue = issues.find(item => item.path === `commands.${index}.description.${lang}`)
                  const count = [...command.description[lang]].length
                  const field = `command-${index}-${lang}`
                  return (
                    <Field key={lang} data-invalid={!!issue}>
                      <div className="flex items-center justify-between"><FieldLabel htmlFor={field}>{t(lang === "vi" ? "language.vietnamese" : "language.english")}</FieldLabel>
                        <span className="text-xs text-muted-foreground">{count}/256</span>
                      </div>
                      <Input id={field} onFocus={() => setExpanded(command.name)} className="scroll-mt-44" value={command.description[lang]} aria-label={`/${command.name} · ${lang.toUpperCase()}`}
                        aria-invalid={!!issue} aria-describedby={issue ? field+"-err" : undefined}
                        onChange={event => change(index, { ...command, description: { ...command.description, [lang]: event.target.value } })} />
                      {issue && <span id={field+"-err"} className="text-destructive">{count > 256 ? t("menu.over", { count: count - 256 }) : issueText(t, issue)}</span>}
                    </Field>
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>
      <p className="mt-3 text-xs leading-5 text-muted-foreground">{t("menu.placeholderHint")}</p>
    </>
  )
}

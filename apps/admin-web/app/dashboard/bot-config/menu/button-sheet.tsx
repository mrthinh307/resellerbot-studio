import { useEffect, useRef, useState } from "react"

import type { CategoryOption } from "@/app/dashboard/products/product-form"
import { useLocale } from "@/components/locale-provider"
import { TelegramEmojiPicker, insertEmojiAtSelection } from "@/components/telegram-emoji-picker"
import { Button } from "@/components/ui/button"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Input } from "@/components/ui/input"
import {
  Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle,
} from "@/components/ui/sheet"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { adminRequestForBot } from "@/lib/admin-api"
import { localeValues, type Locale } from "@/lib/i18n/locale"

import { MenuConfirmation } from "./confirm"
import { actionName, type MenuButton } from "./menu"

function CategoryPicker({ botId, value, select, onLoad, attempted }: {
  onLoad: (data: CategoryOption[]) => void
  attempted: boolean
  botId: number
  value?: number
  select: (id: number) => void
}) {
  const { t, locale } = useLocale()
  const [options, setOptions] = useState<CategoryOption[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    const request = new AbortController()
    adminRequestForBot<CategoryOption[]>(botId, "/categories/options", { signal: request.signal })
      .then(data => {
        if (request.signal.aborted) return
        const visible = data.filter(item => item.is_visible)
        setOptions(visible)
        onLoad(visible)
      })
      .catch(() => { if (!request.signal.aborted) setFailed(true) })
    return () => request.abort()
  }, [botId, retry, onLoad])
  if (failed) {
    return (
      <div role="alert" className="flex items-center justify-between gap-2">
        {t("api.requestFailed")}
        <Button variant="outline" onClick={() => { setFailed(false); setRetry(retry + 1) }}>
          {t("common.tryAgain")}
        </Button>
      </div>
    )
  }
  const invalid = !!options && (!options.length || (!!value && !options.some(item => item.id === value)) || (attempted && !value))
  const items = (options ?? []).map(item => ({
    value: String(item.id), label: item[`name_${locale}`] || item.name_vi,
  }))
  return (
    <Field data-invalid={invalid}>
      <FieldLabel htmlFor="menu-category">{t("menu.category")}</FieldLabel>
      <Select items={items} value={items.some(item => item.value === String(value)) ? String(value) : null}
        disabled={!items.length} onValueChange={id => { if (id !== null) select(Number(id)) }}>
        <SelectTrigger id="menu-category" className="w-full" aria-invalid={invalid}
          aria-describedby={invalid ? "category-problem" : undefined}>
          <SelectValue placeholder={t(options === null ? "common.loading" : "menu.category")} />
        </SelectTrigger>
        <SelectContent>
          <SelectGroup>
            {items.map(item => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}
          </SelectGroup>
        </SelectContent>
      </Select>
      {invalid ? (
        <span id="category-problem" className="text-destructive">{t(options?.length ? "menu.issue.unavailable_category" : "menu.noneVisible")}</span>
      ) : null}
    </Field>
  )
}

function ButtonLabel({ lang, value, update, problem }: {
  lang: Locale
  value: string
  update: (next: string) => void
  problem: string | null
}) {
  const { t } = useLocale()
  const input = useRef<HTMLInputElement>(null)
  return (
    <Field data-invalid={!!problem}>
      <div className="flex items-center justify-between">
        <FieldLabel htmlFor={`menu-label-${lang}`}>{t("menu.label")} · {lang.toUpperCase()}</FieldLabel>
        <span className="text-xs tabular-nums text-muted-foreground">{[...value].length}/64</span>
      </div>
      <div className="flex items-center gap-2">
        <Input
          id={`menu-label-${lang}`}
          data-testid={`menu-label-${lang}`}
          ref={input}
          value={value}
          className="flex-1"
          aria-invalid={!!problem}
          aria-describedby={problem ? "problem-" + lang : undefined}
          onChange={event => update(event.target.value)}
        />
        <TelegramEmojiPicker
          label={t(lang === "vi" ? "categories.insertEmojiVietnamese" : "categories.insertEmojiEnglish")}
          onSelect={emoji => {
            const { nextValue, nextCursor } = insertEmojiAtSelection(value, input.current, emoji)
            update(nextValue)
            requestAnimationFrame(() => {
              input.current?.focus()
              input.current?.setSelectionRange(nextCursor, nextCursor)
            })
          }}
        />
      </div>
      {problem && <span className="text-destructive" id={"problem-" + lang}>{problem}</span>}
    </Field>
  )
}

export function ButtonSheet({ botId, initial, actions, adding, quick, copying, position, others, close, apply }: {
  botId: number
  initial: MenuButton
  actions: string[]
  adding: boolean
  copying: boolean
  position: string
  others: MenuButton[]
  quick: boolean
  close: () => void
  apply: (button: MenuButton) => void
}) {
  const { t } = useLocale()
  const [button, setButton] = useState(initial)
  const [attempted, setAttempted] = useState(false)
  const [confirmClose, setConfirmClose] = useState(false)
  const [categories, setCategories] = useState<CategoryOption[] | null>(null)
  const actionMemory = useRef(new Map<string, MenuButton["action"]>())
  const form = useRef<HTMLDivElement>(null)
  const { label, action } = button
  const actionItems = actions.map(value => ({ value, label: actionName(t, value) }))
  const content = action.content ?? { vi: "", en: "" }
  function labelProblem(lang: Locale) {
    const text = label[lang].trim().normalize("NFC")
    if (!text) return attempted ? t("menu.issue.required") : null
    if ([...text].length > 64 || text.startsWith("/") || /\p{Cc}/u.test(text)) return t("menu.issue.invalid_label")
    if (quick && others.some(item => item.label[lang].trim().normalize("NFC") === text)) return t("menu.issue.duplicate_label")
    return null
  }
  const badUrl = action.type === "core.url" && (
    !action.url || action.url.length > 2048 || !/^https:\/\/[^/@\s\\]+(?:[/?#][^\s\\]*)?$/i.test(action.url) ||
    !URL.canParse(action.url) || new URL(action.url).port === "0"
  )
  const missingCategory = action.type === "store.category" && !categories?.some(item => item.id === action.category_id)
  const badMessage = (lang: Locale) => action.type === "core.message" &&
    (!content[lang].trim() || [...content[lang]].length > 4096)
  const changed = JSON.stringify(initial) !== JSON.stringify(button)
  useEffect(() => {
    if (!changed) return
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [changed])
  function dismiss() {
    if (changed) setConfirmClose(true)
    else close()
  }
  function submit() {
    setAttempted(true)
    if (localeValues.some(lang => !label[lang].trim() || labelProblem(lang)) || badUrl || missingCategory || localeValues.some(badMessage) || !actions.includes(action.type)) {
      requestAnimationFrame(() => {
        const invalid = form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')
        invalid?.scrollIntoView({ block: "center" })
        invalid?.focus()
      })
      return
    }
    apply({ ...button, label: { vi: label.vi.trim(), en: label.en.trim() } })
  }

  return (
    <Sheet open onOpenChange={open => { if (!open) dismiss() }}>
      <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-lg">
        <SheetHeader>
          <SheetTitle>{t(copying ? "menu.duplicateTitle" : adding ? "menu.add" : "menu.edit")}</SheetTitle>
          <SheetDescription>{copying && quick ? t("menu.duplicateHint") : position + " · " + t(quick ? "menu.quick_menu" : "menu.inline_menu")}</SheetDescription>
        </SheetHeader>
        <form className="flex min-h-0 flex-1 flex-col" noValidate onSubmit={event => {
          event.preventDefault()
          submit()
        }}>
          <div ref={form} className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {localeValues.map(lang => (
                <ButtonLabel key={lang} lang={lang} value={label[lang]}
                  problem={labelProblem(lang)}
                  update={value => setButton({ ...button, label: { ...label, [lang]: value } })}
                />
              ))}
              <Field>
                <FieldLabel htmlFor="menu-action">{t("menu.action")}</FieldLabel>
                <Select items={actionItems} value={actions.includes(action.type) ? action.type : null}
                  onValueChange={type => {
                    if (!type || type === action.type) return
                    actionMemory.current.set(action.type, action)
                    setAttempted(false)
                    setCategories(null)
                    setButton({ ...button, action: actionMemory.current.get(type) ?? { type } })
                  }}>
                  <SelectTrigger id="menu-action" data-testid="menu-action" className="w-full" aria-invalid={!actions.includes(action.type)}>
                    <SelectValue placeholder={t("menu.issue.unavailable_action")} />
                  </SelectTrigger>
                  <SelectContent>
                    {(["core", "store"] as const).map(group => (
                      <SelectGroup key={group}>
                        <SelectLabel>{t(group === "core" ? "menu.groupCore" : "menu.groupStore")}</SelectLabel>
                        {actionItems.filter(item => item.value.startsWith(group + ".")).map(item => (
                          <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>
                        ))}
                      </SelectGroup>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
              {action.type === "store.category" && (
                <CategoryPicker botId={botId} attempted={attempted} onLoad={setCategories} value={action.category_id}
                  select={category_id => setButton({ ...button, action: { ...action, category_id } })}
                />
              )}
              {action.type === "core.url" && (
                <Field data-invalid={attempted && badUrl}>
                  <FieldLabel htmlFor="menu-url">{t("menu.url")}</FieldLabel>
                  <Input id="menu-url" type="url" placeholder="https://" aria-describedby="menu-url-help" value={action.url ?? ""} aria-invalid={attempted && badUrl}
                    onChange={event => setButton({ ...button, action: { ...action, url: event.target.value } })}
                  />
                  <span id="menu-url-help" className={attempted && badUrl ? "text-destructive" : "text-xs text-muted-foreground"}>
                    {attempted && badUrl ? t("menu.issue.invalid_url") : quick ? t("menu.urlHelp") : null}
                  </span>
                </Field>
              )}
              {action.type === "core.message" && localeValues.map(lang => (
                <Field key={lang} data-invalid={attempted && badMessage(lang)}>
                  <div className="flex items-center justify-between"><FieldLabel htmlFor={`msg-text-${lang}`}>{t("menu.customContent")} · {lang.toUpperCase()}</FieldLabel>
                    <span className="text-xs text-muted-foreground">{[...content[lang]].length}/4096</span>
                  </div>
                  <Textarea id={`msg-text-${lang}`} value={content[lang]} aria-invalid={attempted && badMessage(lang)} aria-describedby={attempted && badMessage(lang) ? "msg-" + lang : undefined}
                    onChange={event => setButton({
                      ...button, action: { ...action, content: { ...content, [lang]: event.target.value } },
                    })}
                  />
                  {attempted && badMessage(lang) && (
                    <span className="text-destructive" id={"msg-" + lang}>
                      {t(content[lang].trim() ? "menu.issue.too_long" : "menu.issue.required")}
                    </span>
                  )}
                </Field>
              ))}
              <Field orientation="horizontal">
                <FieldLabel htmlFor="menu-visible">{t("menu.visible")}</FieldLabel>
                <Switch id="menu-visible" checked={button.visible} onCheckedChange={visible => setButton({ ...button, visible })} />
              </Field>
            </FieldGroup>
          </div>
          <SheetFooter className="border-t">
            <Button type="submit" data-testid="menu-apply" disabled={action.type === "store.category" && !categories?.length}>{t("menu.apply")}</Button>
            <Button type="button" variant="outline" onClick={dismiss}>{t("common.cancel")}</Button>
          </SheetFooter>
        </form>
        <MenuConfirmation value={confirmClose ? {
          title: t("menu.unsavedButton"), action: t("menu.discardButton"), description: t("menu.leave"),
          destructive: true, confirm: close,
        } : null} close={() => setConfirmClose(false)} />
      </SheetContent>
    </Sheet>
  )
}

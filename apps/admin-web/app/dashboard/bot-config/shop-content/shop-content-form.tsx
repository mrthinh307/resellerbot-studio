"use client"

import { useRef, useState, type ChangeEvent } from "react"
import {
  BoldIcon,
  CheckCircle2Icon,
  CheckIcon,
  GlobeIcon,
  HelpCircleIcon,
  ImageIcon,
  ItalicIcon,
  Link2Icon,
  RotateCcwIcon,
  SparklesIcon,
  StoreIcon,
  UploadIcon,
  XIcon,
} from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import {
  TelegramEmojiPicker,
  insertEmojiAtSelection,
} from "@/components/telegram-emoji-picker"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Switch } from "@/components/ui/switch"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import type { MessageKey } from "@/lib/i18n/locale"

import { useBotConfig, type ActivationChannel } from "../bot-config-store"

const MAX_BANNER_BYTES = 5 * 1024 * 1024
const ACCEPTED_BANNER_TYPES = new Set(["image/jpeg", "image/png", "image/webp"])
const MAX_RICH_TEXT_LENGTH = 1000

const BASE_TEMPLATE_VARIABLES = ["{shop}", "{order_code}", "{product}"] as const

const CHANNEL_SPECIFIC_VARIABLE: Record<ActivationChannel, string> = {
  email: "{email}",
  phone: "{phone}",
  custom: "{target}",
}

type RichTelegramFieldProps = {
  id: string
  label: string
  value: string
  onChange: (nextValue: string) => void
  placeholder: string
  helperText: string
  rows?: number
  maxLength?: number
}

function RichTelegramField({
  id,
  label,
  value,
  onChange,
  placeholder,
  helperText,
  rows = 3,
  maxLength = MAX_RICH_TEXT_LENGTH,
}: RichTelegramFieldProps) {
  const { t } = useLocale()
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)

  function insertPlainText(text: string) {
    const textarea = textareaRef.current
    const { nextValue, nextCursor } = insertEmojiAtSelection(value, textarea, text, maxLength)
    if (nextValue === value) {
      toast.error(t("richText.maxLength", { count: maxLength }))
      return
    }
    onChange(nextValue)
    window.requestAnimationFrame(() => {
      const target = textareaRef.current
      if (!target) return
      target.focus()
      target.setSelectionRange(nextCursor, nextCursor)
    })
  }

  function wrapSelection(openTag: string, closeTag: string, fallbackText: string) {
    const textarea = textareaRef.current
    const start = textarea?.selectionStart ?? value.length
    const end = textarea?.selectionEnd ?? value.length
    const selected = value.slice(start, end)
    const innerText = selected.length > 0 ? selected : fallbackText
    const wrapped = `${openTag}${innerText}${closeTag}`
    const nextValue = value.slice(0, start) + wrapped + value.slice(end)

    if (nextValue.length > maxLength) {
      toast.error(t("richText.maxLength", { count: maxLength }))
      return
    }

    onChange(nextValue)
    window.requestAnimationFrame(() => {
      const target = textareaRef.current
      if (!target) return
      target.focus()
      if (selected.length > 0) {
        const nextCursor = start + wrapped.length
        target.setSelectionRange(nextCursor, nextCursor)
      } else {
        const innerStart = start + openTag.length
        target.setSelectionRange(innerStart, innerStart + fallbackText.length)
      }
    })
  }

  return (
    <Field>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <FieldLabel htmlFor={id}>
          <span>{label}</span>
          <Badge variant="outline">{t("richText.optional")}</Badge>
        </FieldLabel>

        <div className="flex flex-wrap items-center gap-1.5">
          <TelegramEmojiPicker
            label={t("richText.insertEmojiInto", { label })}
            onSelect={(emoji) => insertPlainText(emoji)}
          />
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            aria-label={t("richText.boldText", { label })}
            title={t("richText.boldTitle")}
            onClick={() => wrapSelection("<b>", "</b>", t("richText.boldFallback"))}
          >
            <BoldIcon className="size-3.5" />
          </Button>
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            aria-label={t("richText.italicText", { label })}
            title={t("richText.italicTitle")}
            onClick={() => wrapSelection("<i>", "</i>", t("richText.italicFallback"))}
          >
            <ItalicIcon className="size-3.5" />
          </Button>
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            aria-label={t("richText.insertLink", { label })}
            title={t("richText.linkTitle")}
            onClick={() => wrapSelection('<a href="https://example.com">', "</a>", t("richText.linkFallback"))}
          >
            <Link2Icon className="size-3.5" />
          </Button>

          <Popover>
            <PopoverTrigger
              render={
                <Button type="button" variant="outline" size="sm">
                  <HelpCircleIcon />
                  {t("richText.emojiIdTip")}
                </Button>
              }
            />
            <PopoverContent className="w-80 p-3 text-xs leading-relaxed" align="end">
              <p className="font-medium text-foreground">{t("richText.customEmojiId")}</p>
              <p className="mt-1 text-muted-foreground">
                Copy a custom emoji&apos;s numeric ID from Telegram Web/Desktop and insert it using{" "}
                <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px] text-foreground">
                  &lt;tg-emoji emoji-id=&quot;5368324170671202286&quot;&gt;⚡&lt;/tg-emoji&gt;
                </code>{" "}
                when your bot owner has Telegram Premium or a Fragment username.
              </p>
            </PopoverContent>
          </Popover>
        </div>
      </div>

      <Textarea
        ref={textareaRef}
        id={id}
        rows={rows}
        maxLength={maxLength}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
      />
      <FieldDescription>{helperText}</FieldDescription>
    </Field>
  )
}

export function ShopContentForm() {
  const { t } = useLocale()
  const { state, updateField, updateTemplate, resetTemplates, saveConfig } = useBotConfig()

  const [activeChannel, setActiveChannel] = useState<ActivationChannel>("email")
  const [validationError, setValidationError] = useState<MessageKey | null>(null)

  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const viTextareaRef = useRef<HTMLTextAreaElement | null>(null)
  const enTextareaRef = useRef<HTMLTextAreaElement | null>(null)
  const lastFocusedLangRef = useRef<"vi" | "en">("vi")

  const availableVariables = [...BASE_TEMPLATE_VARIABLES, CHANNEL_SPECIFIC_VARIABLE[activeChannel]]
  const currentTemplates = state.completionTemplates[activeChannel]

  function handleBannerFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return

    if (!ACCEPTED_BANNER_TYPES.has(file.type)) {
      toast.error(t("shopContent.invalidImage"))
      event.target.value = ""
      return
    }

    if (file.size > MAX_BANNER_BYTES) {
      toast.error(t("shopContent.imageTooLarge"))
      event.target.value = ""
      return
    }

    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result !== "string") {
        toast.error(t("shopContent.readImageFailed"))
        return
      }
      updateField("bannerDataUrl", reader.result)
      updateField("bannerFileName", file.name)
    }
    reader.onerror = () => {
      toast.error(t("shopContent.readImageFailed"))
    }
    reader.readAsDataURL(file)
    event.target.value = ""
  }

  function handleRemoveBanner() {
    updateField("bannerDataUrl", null)
    updateField("bannerFileName", null)
    if (fileInputRef.current) {
      fileInputRef.current.value = ""
    }
  }

  function insertIntoTemplate(lang: "vi" | "en", text: string) {
    const textarea = lang === "vi" ? viTextareaRef.current : enTextareaRef.current
    const currentValue = state.completionTemplates[activeChannel][lang]
    const { nextValue, nextCursor } = insertEmojiAtSelection(currentValue, textarea, text)
    updateTemplate(activeChannel, lang, nextValue)
    lastFocusedLangRef.current = lang

    window.requestAnimationFrame(() => {
      const target = lang === "vi" ? viTextareaRef.current : enTextareaRef.current
      if (!target) return
      target.focus()
      target.setSelectionRange(nextCursor, nextCursor)
    })
  }

  function insertVariable(variable: string) {
    insertIntoTemplate(lastFocusedLangRef.current, variable)
  }

  function handleSave() {
    if (state.shopName.trim().length === 0) {
      setValidationError("shopContent.nameRequired")
      document.getElementById("shop-name")?.focus()
      return
    }
    setValidationError(null)
    saveConfig()
  }

  return (
    <div className="flex flex-col gap-6">
      {validationError ? <AdminNotice error>{t(validationError)}</AdminNotice> : null}

      {/* Card 1 — Shop Settings */}
      <Card>
        <CardHeader className="border-b">
          <div className="flex items-start gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <StoreIcon className="size-4" />
            </div>
            <div className="flex flex-col gap-1">
              <CardTitle>{t("shopContent.settingsTitle")}</CardTitle>
              <CardDescription>{t("shopContent.settingsDescription")}</CardDescription>
            </div>
          </div>
        </CardHeader>

        <CardContent>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,320px)_1fr]">
            {/* Left — Shop banner */}
            <div className="flex flex-col gap-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium text-foreground">{t("shopContent.banner")}</span>
                <Badge variant="outline">16:9</Badge>
              </div>

              <div className="relative flex aspect-video w-full items-center justify-center overflow-hidden rounded-lg border border-dashed bg-muted/30">
                {state.bannerDataUrl ? (
                  <>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={state.bannerDataUrl}
                      alt={t("shopContent.bannerPreview")}
                      className="size-full object-cover"
                    />
                    <Button
                      type="button"
                      variant="secondary"
                      size="icon-xs"
                      aria-label={t("shopContent.removeBanner")}
                      onClick={handleRemoveBanner}
                      className="absolute top-2 right-2 shadow-sm"
                    >
                      <XIcon className="size-3.5" />
                    </Button>
                  </>
                ) : (
                  <div className="flex flex-col items-center gap-1.5 px-4 text-center">
                    <ImageIcon className="size-6 text-muted-foreground" />
                    <span className="text-xs text-muted-foreground">{t("shopContent.noBanner")}</span>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate text-xs text-muted-foreground">
                  {state.bannerFileName ?? t("shopContent.bannerFileTypes")}
                </span>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => fileInputRef.current?.click()}
                >
                  <UploadIcon />
                  {t("shopContent.uploadBanner")}
                </Button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  className="hidden"
                  onChange={handleBannerFileChange}
                />
              </div>
            </div>

            {/* Right — Shop name & Support contacts */}
            <FieldGroup>
              <Field data-invalid={Boolean(validationError) && state.shopName.trim().length === 0}>
                <FieldLabel htmlFor="shop-name">
                  <span>{t("shopContent.shopName")}</span>
                  <Badge variant="secondary">{t("common.required")}</Badge>
                </FieldLabel>
                <Input
                  id="shop-name"
                  value={state.shopName}
                  onChange={(event) => {
                    const nextValue = event.target.value
                    updateField("shopName", nextValue)
                    if (validationError && nextValue.trim().length > 0) {
                      setValidationError(null)
                    }
                  }}
                  maxLength={120}
                  required
                  aria-invalid={Boolean(validationError) && state.shopName.trim().length === 0}
                  placeholder="My TeleBot Shop"
                />
              </Field>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field>
                  <FieldLabel htmlFor="telegram-support">{t("shopContent.telegramSupport")}</FieldLabel>
                  <Input
                    id="telegram-support"
                    placeholder="@support_shop"
                    value={state.telegramSupport}
                    onChange={(event) => updateField("telegramSupport", event.target.value)}
                  />
                </Field>

                <Field>
                  <FieldLabel htmlFor="zalo-support">{t("shopContent.zaloSupport")}</FieldLabel>
                  <Input
                    id="zalo-support"
                    placeholder={t("shopContent.zaloPhone")}
                    value={state.zaloSupport}
                    onChange={(event) => updateField("zaloSupport", event.target.value)}
                  />
                </Field>
              </div>
            </FieldGroup>
          </div>
        </CardContent>
      </Card>

      {/* Card 2 — Bot Display Content */}
      <Card>
        <CardHeader className="border-b">
          <div className="flex items-start gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <SparklesIcon className="size-4" />
            </div>
            <div className="flex flex-col gap-1">
              <CardTitle>{t("shopContent.displayTitle")}</CardTitle>
              <CardDescription>{t("shopContent.displayDescription")}</CardDescription>
            </div>
          </div>
        </CardHeader>

        <CardContent>
          <FieldGroup>
            <RichTelegramField
              id="shop-tagline"
              label={t("shopContent.tagline")}
              value={state.tagline}
              onChange={(nextValue) => updateField("tagline", nextValue)}
              placeholder={t("shopContent.taglinePlaceholder")}
              helperText={t("shopContent.taglineHelp")}
              rows={3}
            />

            <div className="flex items-start gap-2.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-sm text-emerald-900 dark:text-emerald-200">
              <GlobeIcon className="mt-0.5 size-4 shrink-0" />
              <p>
                <span className="font-medium">{t("shopContent.autoTranslate")}</span>{" "}
                {t("shopContent.autoTranslateDescription")}
              </p>
            </div>

            <RichTelegramField
              id="custom-support-message"
              label={t("shopContent.customSupport")}
              value={state.customSupportMessage}
              onChange={(nextValue) => updateField("customSupportMessage", nextValue)}
              placeholder={t("shopContent.customSupportPlaceholder")}
              helperText={t("shopContent.customSupportHelp")}
              rows={3}
            />
          </FieldGroup>
        </CardContent>
      </Card>

      {/* Card 3 — Activation / Completion Messages */}
      <Card>
        <CardHeader className="border-b">
          <div className="flex items-start gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <CheckCircle2Icon className="size-4" />
            </div>
            <div className="flex flex-col gap-1">
              <CardTitle>{t("shopContent.completionTitle")}</CardTitle>
              <CardDescription>{t("shopContent.completionDescription")}</CardDescription>
            </div>
          </div>
          <CardAction>
            <Button type="button" variant="outline" size="sm" onClick={resetTemplates}>
              <RotateCcwIcon />
              {t("shopContent.defaultTemplates")}
            </Button>
          </CardAction>
        </CardHeader>

        <CardContent className="flex flex-col gap-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Tabs
              value={activeChannel}
              onValueChange={(val) => setActiveChannel(val as ActivationChannel)}
            >
              <TabsList>
                <TabsTrigger value="email">{t("shopContent.channelEmail")}</TabsTrigger>
                <TabsTrigger value="phone">{t("shopContent.channelPhone")}</TabsTrigger>
                <TabsTrigger value="custom">{t("shopContent.channelCustom")}</TabsTrigger>
              </TabsList>
            </Tabs>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-muted-foreground">{t("shopContent.availableVariables")}</span>
              {availableVariables.map((variable) => (
                <Button
                  key={variable}
                  type="button"
                  variant="outline"
                  size="xs"
                  className="font-mono"
                  onClick={() => insertVariable(variable)}
                >
                  {variable}
                </Button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Field>
              <div className="flex items-center justify-between gap-2">
                <FieldLabel htmlFor={`template-${activeChannel}-vi`}>{t("shopContent.templateVietnamese")}</FieldLabel>
                <TelegramEmojiPicker
                  label={t("shopContent.templateInsertEmojiVi")}
                  onSelect={(emoji) => insertIntoTemplate("vi", emoji)}
                />
              </div>
              <Textarea
                ref={viTextareaRef}
                id={`template-${activeChannel}-vi`}
                lang="vi"
                rows={5}
                value={currentTemplates.vi}
                onFocus={() => {
                  lastFocusedLangRef.current = "vi"
                }}
                onChange={(event) => updateTemplate(activeChannel, "vi", event.target.value)}
              />
            </Field>

            <Field>
              <div className="flex items-center justify-between gap-2">
                <FieldLabel htmlFor={`template-${activeChannel}-en`}>
                  {t("shopContent.templateEnglish")}
                </FieldLabel>
                <TelegramEmojiPicker
                  label={t("shopContent.templateInsertEmojiEn")}
                  onSelect={(emoji) => insertIntoTemplate("en", emoji)}
                />
              </div>
              <Textarea
                ref={enTextareaRef}
                id={`template-${activeChannel}-en`}
                lang="en"
                rows={5}
                value={currentTemplates.en}
                onFocus={() => {
                  lastFocusedLangRef.current = "en"
                }}
                onChange={(event) => updateTemplate(activeChannel, "en", event.target.value)}
              />
            </Field>
          </div>

          <div className="flex items-center justify-between gap-4 rounded-lg border p-3.5">
            <div className="flex flex-col gap-0.5">
              <label
                htmlFor="shop-show-api-key"
                className="text-sm font-medium text-foreground"
              >
                {t("shopContent.showApiKey")}
              </label>
              <p className="text-xs text-muted-foreground">
                {t("shopContent.showApiKeyDescription")}
              </p>
            </div>
            <Switch
              id="shop-show-api-key"
              checked={state.showApiKeyButton}
              onCheckedChange={(checked) => updateField("showApiKeyButton", checked)}
            />
          </div>
        </CardContent>

        <CardFooter className="flex flex-wrap items-center justify-between gap-3 border-t">
          <p className="text-xs text-muted-foreground">
            {t("shopContent.localPreviewSave")}
          </p>
          <Button type="button" onClick={handleSave}>
            <CheckIcon />
            {t("shopContent.saveChanges")}
          </Button>
        </CardFooter>
      </Card>
    </div>
  )
}

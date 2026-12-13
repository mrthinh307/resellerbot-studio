import enMessages from "./messages.en"
import viMessages from "./messages.vi"

export const LOCALE_COOKIE = "admin_locale"
export const localeValues = ["vi", "en"] as const

export type Locale = (typeof localeValues)[number]
export type MessageKey = keyof typeof viMessages
export type TranslationValues = Record<string, string | number>
export type Translator = (key: MessageKey, values?: TranslationValues) => string

const dictionaries: Record<Locale, Record<MessageKey, string>> = {
  vi: viMessages,
  en: enMessages,
}

export function resolveLocale(value: string | undefined): Locale {
  return value === "en" ? "en" : "vi"
}

export function localeTag(locale: Locale): string {
  return locale === "vi" ? "vi-VN" : "en-US"
}

export function translate(locale: Locale, key: MessageKey, values?: TranslationValues): string {
  const message = dictionaries[locale][key]
  if (!values) return message

  return message.replace(/\{([a-zA-Z0-9_]+)\}/g, (placeholder, name: string) => {
    const value = values[name]
    return value === undefined ? placeholder : String(value)
  })
}

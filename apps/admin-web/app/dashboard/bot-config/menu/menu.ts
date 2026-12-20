import type { Locale, MessageKey, Translator } from "@/lib/i18n/locale"

export type LocalText = Record<Locale, string>
export type MenuKind = "quick_menu" | "inline_menu"
export type MenuButton = {
  id: string
  label: LocalText
  visible: boolean
  action: { type: string; category_id?: number; content?: LocalText; url?: string }
}
export type MenuRows = MenuButton[][]
export type MenuConfig = {
  schema_version: 1
  template_id: "blank" | "basic_store" | "full_store" | "support"
  welcome: LocalText & { mode: "default" | "custom" }
  quick_menu: { enabled: boolean; rows: MenuRows }
  inline_menu: { enabled: boolean; rows: MenuRows; show_after_welcome: boolean }
  commands: { name: string; enabled: boolean; description: LocalText }[]
}
export type Issue = { path: string; code: string }
export type MenuSnapshot = {
  draft_config: MenuConfig | null
  published_config: MenuConfig
  revision: number
  published_version: number
  commands_synced_version: number | null
  has_previous: boolean
  issues: Issue[]
}
export type Preview = { welcome: LocalText; issues: Issue[] }

const commandActions: Record<string, string> = {
  products: "store.catalog", wallet: "store.wallet", api: "store.api",
  support: "core.support", warranty: "store.warranty",
}

export function commandAllowed(name: string, actions: string[]) {
  return !commandActions[name] || actions.includes(commandActions[name])
}

export function normalizeRows(config: MenuConfig): MenuConfig {
  return {
    ...config,
    quick_menu: { ...config.quick_menu, rows: config.quick_menu.rows.filter(row => row.length) },
    inline_menu: { ...config.inline_menu, rows: config.inline_menu.rows.filter(row => row.length) },
  }
}

export function actionName(t: Translator, type: string) {
  return t(`menu.action.${type}` as MessageKey) ?? t("menu.issue.unavailable_action")
}

export function issueText(t: Translator, issue: Issue) {
  return t(`menu.issue.${issue.code}` as MessageKey) ?? t("api.validationError")
}

export function issueLocation(t: Translator, config: MenuConfig, path: string) {
  const [tab, index, row, column] = path.split(".")
  const language = path.match(/\.(vi|en)$/)?.[1]?.toUpperCase()
  const position = index === "rows" && column !== undefined
    ? t("menu.location", { row: Number(row) + 1, button: Number(column) + 1 })
    : tab === "commands" && config.commands[Number(index)]
      ? "/" + config.commands[Number(index)].name
      : null
  return [t(`menu.${tab}` as MessageKey), position, language].filter(Boolean).join(" · ")
}

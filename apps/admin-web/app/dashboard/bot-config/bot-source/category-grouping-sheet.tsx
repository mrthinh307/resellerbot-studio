"use client"

import { useState } from "react"
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CheckIcon,
  EyeIcon,
  Loader2Icon,
  PlusIcon,
  SearchIcon,
  SparklesIcon,
  Trash2Icon,
} from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import {
  adminErrorText,
  type CategoryGroupingConfig,
  type CategoryGroupingRule,
  type GroupingPreviewResponse,
  type SupplierSourceItem,
} from "@/lib/admin-api"
import type { MessageKey } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

import { useBotConfig } from "../bot-config-store"

type EditableGroupingRule = {
  id: string
  category_name_vi: string
  category_name_en: string
  keywordsText: string
  product_types: string[]
}

const PRODUCT_TYPE_CHIPS: Array<{ value: string; labelKey: MessageKey }> = [
  { value: "account", labelKey: "groupingSheet.productTypeAccount" },
  { value: "slot", labelKey: "groupingSheet.productTypeSlot" },
  { value: "upgrade_account", labelKey: "groupingSheet.productTypeUpgrade" },
  { value: "admin_ultra_invite", labelKey: "groupingSheet.productTypeInvite" },
]

function toEditableRule(rule: CategoryGroupingRule): EditableGroupingRule {
  return {
    id: rule.id,
    category_name_vi: rule.category_name_vi,
    category_name_en: rule.category_name_en,
    keywordsText: rule.keywords.join(", "),
    product_types: [...rule.product_types],
  }
}

function createEmptyRule(index: number): EditableGroupingRule {
  return {
    id: `rule_${Date.now()}_${index}`,
    category_name_vi: "",
    category_name_en: "",
    keywordsText: "",
    product_types: [],
  }
}

function parseKeywords(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean)
}

export function CategoryGroupingSheet({
  open,
  source,
  onClose,
}: {
  open: boolean
  source: SupplierSourceItem | null
  onClose: () => void
}) {
  const { t } = useLocale()
  const { loadGroupingPreset, previewSourceGrouping, applySourceGrouping } = useBotConfig()

  const initialConfig = source?.category_rules
  const [fallbackVi, setFallbackVi] = useState(
    initialConfig?.fallback_category_vi || "Sản phẩm khác",
  )
  const [fallbackEn, setFallbackEn] = useState(
    initialConfig?.fallback_category_en || "Other Products",
  )
  const [rules, setRules] = useState<EditableGroupingRule[]>(() =>
    initialConfig ? initialConfig.rules.map(toEditableRule) : [],
  )
  const [preview, setPreview] = useState<GroupingPreviewResponse | null>(null)
  const [ruleSearch, setRuleSearch] = useState("")
  const [error, setError] = useState("")
  const [loadingPreset, setLoadingPreset] = useState(false)
  const [previewing, setPreviewing] = useState(false)
  const [applying, setApplying] = useState(false)

  const busy = loadingPreset || previewing || applying

  function buildConfig(): CategoryGroupingConfig {
    return {
      fallback_category_vi: fallbackVi.trim() || "Sản phẩm khác",
      fallback_category_en: fallbackEn.trim() || "Other Products",
      rules: rules.map((rule, index) => ({
        id: rule.id || `rule_${index + 1}`,
        category_name_vi: rule.category_name_vi.trim(),
        category_name_en: rule.category_name_en.trim(),
        keywords: parseKeywords(rule.keywordsText),
        product_types: rule.product_types,
      })),
    }
  }

  function handleClose() {
    if (busy) return
    onClose()
  }

  async function handleLoadPreset() {
    if (busy) return
    setLoadingPreset(true)
    setError("")
    try {
      const preset = await loadGroupingPreset()
      setFallbackVi(preset.fallback_category_vi)
      setFallbackEn(preset.fallback_category_en)
      setRules(preset.rules.map(toEditableRule))
      setRuleSearch("")
      setPreview(null)
      toast.success(t("groupingSheet.presetLoadedToast"))
    } catch (failure) {
      setError(adminErrorText(failure, t))
    } finally {
      setLoadingPreset(false)
    }
  }

  async function handlePreview() {
    if (!source || busy) return
    setPreviewing(true)
    setError("")
    try {
      const result = await previewSourceGrouping(source.id, buildConfig())
      setPreview(result)
    } catch (failure) {
      setError(adminErrorText(failure, t))
    } finally {
      setPreviewing(false)
    }
  }

  async function handleApply() {
    if (!source || busy) return
    setApplying(true)
    setError("")
    try {
      const result = await applySourceGrouping(source.id, buildConfig())
      if (result) {
        onClose()
      }
    } finally {
      setApplying(false)
    }
  }

  function updateRule(index: number, patch: Partial<EditableGroupingRule>) {
    setRules((prev) => prev.map((rule, idx) => (idx === index ? { ...rule, ...patch } : rule)))
  }

  function toggleProductType(index: number, productType: string) {
    setRules((prev) =>
      prev.map((rule, idx) => {
        if (idx !== index) return rule
        const exists = rule.product_types.includes(productType)
        return {
          ...rule,
          product_types: exists
            ? rule.product_types.filter((item) => item !== productType)
            : [...rule.product_types, productType],
        }
      }),
    )
  }

  function moveRule(index: number, direction: -1 | 1) {
    const target = index + direction
    if (target < 0 || target >= rules.length) return
    setRules((prev) => {
      const next = [...prev]
      const [moved] = next.splice(index, 1)
      next.splice(target, 0, moved)
      return next
    })
  }

  function removeRule(index: number) {
    setRules((prev) => prev.filter((_, idx) => idx !== index))
  }

  function addRule() {
    setRules((prev) => [...prev, createEmptyRule(prev.length + 1)])
  }

  const normalizedRuleSearch = ruleSearch.trim().toLowerCase()
  const visibleRules = rules
    .map((rule, index) => ({ rule, index }))
    .filter(({ rule }) => {
      if (!normalizedRuleSearch) return true
      return (
        rule.category_name_vi.toLowerCase().includes(normalizedRuleSearch) ||
        rule.category_name_en.toLowerCase().includes(normalizedRuleSearch) ||
        rule.keywordsText.toLowerCase().includes(normalizedRuleSearch) ||
        rule.product_types.some((item) => item.toLowerCase().includes(normalizedRuleSearch))
      )
    })

  return (
    <Sheet
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) handleClose()
      }}
    >
      <SheetContent
        className="data-[side=right]:w-full sm:data-[side=right]:max-w-2xl"
        showCloseButton={!busy}
      >
        <SheetHeader className="border-b">
          <SheetTitle>
            {t("groupingSheet.title", { name: source?.name ?? t("botSource.supplierSource") })}
          </SheetTitle>
          <SheetDescription>{t("groupingSheet.description")}</SheetDescription>
        </SheetHeader>

        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 pb-4">
          {error ? <AdminNotice error>{error}</AdminNotice> : null}

          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => void handleLoadPreset()}
            >
              {loadingPreset ? (
                <Loader2Icon className="animate-spin" aria-hidden="true" />
              ) : (
                <SparklesIcon aria-hidden="true" />
              )}
              {t("groupingSheet.loadPreset")}
            </Button>

            <Button type="button" variant="outline" size="sm" disabled={busy} onClick={addRule}>
              <PlusIcon aria-hidden="true" />
              {t("groupingSheet.addRule")}
            </Button>
          </div>

          <FieldGroup>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Field>
                <FieldLabel htmlFor="grouping-fallback-vi">
                  {t("groupingSheet.fallbackVi")}
                </FieldLabel>
                <Input
                  id="grouping-fallback-vi"
                  value={fallbackVi}
                  disabled={busy}
                  onChange={(event) => setFallbackVi(event.target.value)}
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="grouping-fallback-en">
                  {t("groupingSheet.fallbackEn")}
                </FieldLabel>
                <Input
                  id="grouping-fallback-en"
                  value={fallbackEn}
                  disabled={busy}
                  onChange={(event) => setFallbackEn(event.target.value)}
                />
              </Field>
            </div>
          </FieldGroup>

          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <Label className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                {t("groupingSheet.rulesHeading")}
              </Label>
              <Badge variant="secondary">{rules.length}</Badge>
            </div>

            {rules.length === 0 ? (
              <div className="rounded-lg border border-dashed p-5 text-center text-sm text-muted-foreground">
                {t("groupingSheet.emptyRulesHint")}
              </div>
            ) : (
              <div className="space-y-3">
                <div className="relative">
                  <SearchIcon
                    className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <Input
                    value={ruleSearch}
                    disabled={busy}
                    onChange={(event) => setRuleSearch(event.target.value)}
                    placeholder={t("groupingSheet.searchRulesPlaceholder")}
                    className="pl-8"
                  />
                </div>

                {visibleRules.length === 0 ? (
                  <div className="rounded-lg border border-dashed p-5 text-center text-sm text-muted-foreground">
                    {t("groupingSheet.noMatchingRules")}
                  </div>
                ) : (
                  visibleRules.map(({ rule, index }) => (
                    <div
                      key={rule.id}
                      className="space-y-3 rounded-lg border bg-card p-3.5 text-card-foreground"
                    >
                    <div className="flex items-center justify-between gap-2">
                      <Badge variant="outline" className="font-mono text-xs">
                        #{index + 1}
                      </Badge>
                      <div className="flex items-center gap-1">
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          disabled={busy || index === 0}
                          aria-label={t("groupingSheet.moveUp")}
                          onClick={() => moveRule(index, -1)}
                        >
                          <ArrowUpIcon className="size-3.5" />
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          disabled={busy || index === rules.length - 1}
                          aria-label={t("groupingSheet.moveDown")}
                          onClick={() => moveRule(index, 1)}
                        >
                          <ArrowDownIcon className="size-3.5" />
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          disabled={busy}
                          aria-label={t("groupingSheet.removeRule")}
                          className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                          onClick={() => removeRule(index)}
                        >
                          <Trash2Icon className="size-3.5" />
                        </Button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <Field>
                        <FieldLabel htmlFor={`rule-vi-${rule.id}`}>
                          {t("groupingSheet.ruleNameVi")}
                        </FieldLabel>
                        <Input
                          id={`rule-vi-${rule.id}`}
                          value={rule.category_name_vi}
                          disabled={busy}
                          onChange={(event) =>
                            updateRule(index, { category_name_vi: event.target.value })
                          }
                        />
                      </Field>
                      <Field>
                        <FieldLabel htmlFor={`rule-en-${rule.id}`}>
                          {t("groupingSheet.ruleNameEn")}
                        </FieldLabel>
                        <Input
                          id={`rule-en-${rule.id}`}
                          value={rule.category_name_en}
                          disabled={busy}
                          onChange={(event) =>
                            updateRule(index, { category_name_en: event.target.value })
                          }
                        />
                      </Field>
                    </div>

                    <Field>
                      <FieldLabel htmlFor={`rule-kw-${rule.id}`}>
                        {t("groupingSheet.keywordsLabel")}
                      </FieldLabel>
                      <Input
                        id={`rule-kw-${rule.id}`}
                        placeholder={t("groupingSheet.keywordsPlaceholder")}
                        value={rule.keywordsText}
                        disabled={busy}
                        onChange={(event) => updateRule(index, { keywordsText: event.target.value })}
                      />
                    </Field>

                    <div className="space-y-1.5">
                      <Label className="text-xs text-muted-foreground">
                        {t("groupingSheet.productTypesLabel")}
                      </Label>
                      <div className="flex flex-wrap gap-1.5">
                        {PRODUCT_TYPE_CHIPS.map((chip) => {
                          const active = rule.product_types.includes(chip.value)
                          return (
                            <button
                              key={chip.value}
                              type="button"
                              disabled={busy}
                              aria-pressed={active}
                              onClick={() => toggleProductType(index, chip.value)}
                              className={cn(
                                "inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
                                active
                                  ? "border-primary bg-primary text-primary-foreground"
                                  : "border-border bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground",
                              )}
                            >
                              {t(chip.labelKey)}
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  </div>
                  ))
                )}
              </div>
            )}
          </div>

          {preview ? (
            <div className="space-y-3 rounded-lg border bg-muted/25 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-medium text-foreground">
                  {t("groupingSheet.previewButton")}
                </span>
                <Badge variant="outline">
                  {t("groupingSheet.previewSummary", {
                    total: preview.total_products,
                    locked: preview.locked_count,
                    unmatched: preview.unmatched_count,
                  })}
                </Badge>
              </div>

              {preview.total_products === 0 ? (
                <p className="text-xs text-muted-foreground">{t("groupingSheet.noProductsYet")}</p>
              ) : (
                <div className="space-y-2">
                  {preview.buckets.map((bucket, idx) => (
                    <div
                      key={`${bucket.category_name_en}-${idx}`}
                      className="space-y-1.5 rounded-md border bg-background p-2.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5 text-sm font-medium">
                          <span>{bucket.category_name_vi}</span>
                          <span className="text-muted-foreground">/</span>
                          <span className="text-muted-foreground">{bucket.category_name_en}</span>
                          {bucket.is_fallback ? (
                            <Badge variant="outline" className="text-[11px]">
                              {t("groupingSheet.fallbackBadge")}
                            </Badge>
                          ) : null}
                        </div>
                        <Badge variant="secondary">{bucket.matched_count}</Badge>
                      </div>
                      {bucket.sample_products.length > 0 ? (
                        <p className="text-xs text-muted-foreground">
                          <span className="font-medium text-foreground/80">
                            {t("groupingSheet.sampleProducts")}:
                          </span>{" "}
                          {bucket.sample_products.join(", ")}
                        </p>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : null}
        </div>

        <SheetFooter className="flex-row flex-wrap items-center justify-end gap-2 border-t">
          <Button type="button" variant="outline" disabled={busy} onClick={handleClose}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={busy || !source}
            onClick={() => void handlePreview()}
          >
            {previewing ? (
              <Loader2Icon className="animate-spin" aria-hidden="true" />
            ) : (
              <EyeIcon aria-hidden="true" />
            )}
            {previewing ? t("groupingSheet.previewing") : t("groupingSheet.previewButton")}
          </Button>
          <Button type="button" disabled={busy || !source} onClick={() => void handleApply()}>
            {applying ? (
              <Loader2Icon className="animate-spin" aria-hidden="true" />
            ) : (
              <CheckIcon aria-hidden="true" />
            )}
            {applying ? t("groupingSheet.applying") : t("groupingSheet.applyButton")}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}

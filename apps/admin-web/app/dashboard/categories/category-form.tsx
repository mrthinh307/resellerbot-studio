"use client"

import { type FormEvent, useRef, useState } from "react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { insertEmojiAtSelection, TelegramEmojiPicker } from "@/components/telegram-emoji-picker"
import { Button } from "@/components/ui/button"
import { useLocale } from "@/components/locale-provider"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { AdminApiError, adminErrorText, adminRequestForBot, jsonRequest } from "@/lib/admin-api"

export type Category = {
  id: number
  name_vi: string
  name_en: string
  sort_order: number
  is_visible: boolean
  product_count: number
}

export function CategoryForm({ botId, category, onClose, onSaved, onUnauthorized }: {
  botId: number
  category: Category | null
  onClose: () => void
  onSaved: () => void
  onUnauthorized: () => void
}) {
  const { t } = useLocale()
  const [nameEn, setNameEn] = useState(category?.name_en ?? "")
  const [nameVi, setNameVi] = useState(category?.name_vi ?? "")
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)
  const nameEnRef = useRef<HTMLInputElement>(null)
  const nameViRef = useRef<HTMLInputElement>(null)

  function handleSelectEnEmoji(emoji: string) {
    const { nextValue, nextCursor } = insertEmojiAtSelection(nameEn, nameEnRef.current, emoji, 120)
    setNameEn(nextValue)
    requestAnimationFrame(() => {
      nameEnRef.current?.focus()
      nameEnRef.current?.setSelectionRange(nextCursor, nextCursor)
    })
  }

  function handleSelectViEmoji(emoji: string) {
    const { nextValue, nextCursor } = insertEmojiAtSelection(nameVi, nameViRef.current, emoji, 120)
    setNameVi(nextValue)
    requestAnimationFrame(() => {
      nameViRef.current?.focus()
      nameViRef.current?.setSelectionRange(nextCursor, nextCursor)
    })
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    const fields = new FormData(event.currentTarget)
    const trimmedVi = nameVi.trim()
    const trimmedEn = nameEn.trim()
    if (!trimmedVi || !trimmedEn) {
      setError(t("categories.invalidName"))
      return
    }
    submitting.current = true
    setSaving(true)
    setError("")
    try {
      await adminRequestForBot(botId, category ? `/categories/${category.id}` : "/categories", jsonRequest(category ? "PUT" : "POST", {
        name_vi: trimmedVi,
        name_en: trimmedEn,
        sort_order: Number(fields.get("sort_order")),
      }))
      toast.success(t(category ? "categories.saved" : "categories.createdHidden"))
      onSaved()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) onUnauthorized()
      else setError(adminErrorText(failure, t))
    } finally {
      submitting.current = false
      setSaving(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => { if (!open && !submitting.current) onClose() }}>
      <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-md" showCloseButton={!saving}>
        <SheetHeader>
          <SheetTitle>{category ? t("categories.edit") : t("categories.add")}</SheetTitle>
          <SheetDescription>
            {category ? t("categories.editDescription") : t("categories.addDescription")}
          </SheetDescription>
        </SheetHeader>
        <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error && <AdminNotice error>{error}</AdminNotice>}
              <Field>
                <FieldLabel htmlFor="category-name-en">{t("categories.nameEnglish")}</FieldLabel>
                <div className="flex items-center gap-2">
                  <Input
                    ref={nameEnRef}
                    id="category-name-en"
                    name="name_en"
                    value={nameEn}
                    onChange={(event) => setNameEn(event.target.value)}
                    maxLength={120}
                    required
                  />
                  <TelegramEmojiPicker
                    label={t("categories.insertEmojiEnglish")}
                    disabled={saving}
                    onSelect={handleSelectEnEmoji}
                  />
                </div>
              </Field>
              <Field>
                <FieldLabel htmlFor="category-name-vi">{t("categories.nameVietnamese")}</FieldLabel>
                <div className="flex items-center gap-2">
                  <Input
                    ref={nameViRef}
                    id="category-name-vi"
                    name="name_vi"
                    lang="vi"
                    value={nameVi}
                    onChange={(event) => setNameVi(event.target.value)}
                    maxLength={120}
                    required
                  />
                  <TelegramEmojiPicker
                    label={t("categories.insertEmojiVietnamese")}
                    disabled={saving}
                    onSelect={handleSelectViEmoji}
                  />
                </div>
              </Field>
              <div className="rounded-lg border bg-muted/30 p-3">
                <div className="mb-2 text-xs font-medium text-muted-foreground">
                  {t("categories.storefrontPreview")}
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <div className="flex flex-col gap-1">
                    <span className="text-[11px] text-muted-foreground">{t("categories.previewEnglish")}</span>
                    <div className="truncate rounded-md border bg-background px-3 py-1.5 text-center text-sm font-medium shadow-2xs">
                      {nameEn.trim() || t("categories.englishPreview")}
                    </div>
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="text-[11px] text-muted-foreground">{t("categories.previewVietnamese")}</span>
                    <div className="truncate rounded-md border bg-background px-3 py-1.5 text-center text-sm font-medium shadow-2xs" lang="vi">
                      {nameVi.trim() || "Danh mục tiếng Việt"}
                    </div>
                  </div>
                </div>
              </div>
              <Field>
                <FieldLabel htmlFor="category-sort-order">{t("categories.displayOrder")}</FieldLabel>
                <Input id="category-sort-order" name="sort_order" type="number" min={0} max={2147483647} step={1} defaultValue={category?.sort_order ?? 0} required />
                <FieldDescription>{t("categories.lowerNumbersFirst")}</FieldDescription>
              </Field>
            </FieldGroup>
          </div>
          <SheetFooter className="border-t">
            <Button type="submit" disabled={saving}>{saving ? t("common.saving") : t("common.save")}</Button>
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>{t("common.cancel")}</Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}

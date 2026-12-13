"use client"

import { type FormEvent, useState } from "react"
import { EyeIcon, EyeOffIcon, Link2Icon } from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { adminErrorText, type SupplierProviderType } from "@/lib/admin-api"

export type ConnectSourceInput = {
  name: string
  providerType: SupplierProviderType
  apiUrl: string
  apiKey: string
}

function isValidHttpUrl(value: string): boolean {
  try {
    const parsed = new URL(value)
    return parsed.protocol === "http:" || parsed.protocol === "https:"
  } catch {
    return false
  }
}

export function ConnectSourceSheet({
  open,
  onClose,
  onAdd,
}: {
  open: boolean
  onClose: () => void
  onAdd: (source: ConnectSourceInput) => Promise<void>
}) {
  const { t } = useLocale()
  const [name, setName] = useState("")
  const [providerType, setProviderType] = useState<SupplierProviderType>("canboso_v2")
  const [apiUrl, setApiUrl] = useState("")
  const [apiKey, setApiKey] = useState("")
  const [showApiKey, setShowApiKey] = useState(false)
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)

  const providerOptions: Array<{ value: SupplierProviderType; label: string }> = [
    { value: "canboso_v2", label: t("connectSource.providerCanboso") },
    { value: "generic_rest", label: t("connectSource.providerGeneric") },
  ]

  function resetForm() {
    setName("")
    setProviderType("canboso_v2")
    setApiUrl("")
    setApiKey("")
    setShowApiKey(false)
    setError("")
  }

  function handleClose() {
    if (saving) return
    resetForm()
    onClose()
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving) return

    const trimmedName = name.trim()
    const trimmedUrl = apiUrl.trim()
    const trimmedKey = apiKey.trim()

    if (!trimmedName) {
      setError(t("connectSource.nameRequired"))
      return
    }

    if (!trimmedUrl || !isValidHttpUrl(trimmedUrl)) {
      setError(t("connectSource.apiUrlInvalid"))
      return
    }

    if (!trimmedKey) {
      setError(t("connectSource.apiKeyRequired"))
      return
    }

    setSaving(true)
    setError("")
    try {
      await onAdd({
        name: trimmedName,
        providerType,
        apiUrl: trimmedUrl,
        apiKey: trimmedKey,
      })
      resetForm()
      onClose()
    } catch (failure) {
      setError(adminErrorText(failure, t))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) handleClose()
      }}
    >
      <SheetContent
        className="data-[side=right]:w-full sm:data-[side=right]:max-w-md"
        showCloseButton={!saving}
      >
        <SheetHeader>
          <SheetTitle>{t("connectSource.title")}</SheetTitle>
          <SheetDescription>{t("connectSource.description")}</SheetDescription>
        </SheetHeader>

        <form onSubmit={handleSubmit} noValidate className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error ? <AdminNotice error>{error}</AdminNotice> : null}

              <Field>
                <FieldLabel htmlFor="source-provider-type">{t("connectSource.providerType")}</FieldLabel>
                <Select
                  value={providerType}
                  items={providerOptions}
                  disabled={saving}
                  onValueChange={(value) => {
                    if (value === "canboso_v2" || value === "generic_rest") {
                      setProviderType(value)
                    }
                  }}
                >
                  <SelectTrigger id="source-provider-type" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {providerOptions.map((option) => (
                        <SelectItem key={option.value} value={option.value}>
                          {option.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>

              <Field>
                <FieldLabel htmlFor="source-name">{t("connectSource.name")}</FieldLabel>
                <Input
                  id="source-name"
                  placeholder={t("connectSource.nameExample")}
                  value={name}
                  disabled={saving}
                  onChange={(event) => {
                    setName(event.target.value)
                    if (error) setError("")
                  }}
                  required
                />
              </Field>

              <Field>
                <FieldLabel htmlFor="source-api-url">{t("connectSource.apiUrl")}</FieldLabel>
                <Input
                  id="source-api-url"
                  type="url"
                  placeholder="https://api.supplier.example"
                  value={apiUrl}
                  disabled={saving}
                  onChange={(event) => {
                    setApiUrl(event.target.value)
                    if (error) setError("")
                  }}
                  required
                />
                <FieldDescription>{t("connectSource.apiUrlDescription")}</FieldDescription>
              </Field>

              <Field>
                <FieldLabel htmlFor="source-api-key">{t("connectSource.apiKey")}</FieldLabel>
                <div className="relative">
                  <Input
                    id="source-api-key"
                    type={showApiKey ? "text" : "password"}
                    placeholder={t("connectSource.apiKeyPlaceholder")}
                    value={apiKey}
                    disabled={saving}
                    onChange={(event) => {
                      setApiKey(event.target.value)
                      if (error) setError("")
                    }}
                    className="pr-9"
                    autoComplete="off"
                    required
                  />
                  <button
                    type="button"
                    aria-label={t(showApiKey ? "connectSource.hideApiKey" : "connectSource.showApiKey")}
                    onClick={() => setShowApiKey((prev) => !prev)}
                    className="absolute inset-y-0 right-0 flex items-center px-2.5 text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none"
                  >
                    {showApiKey ? (
                      <EyeOffIcon className="size-4" />
                    ) : (
                      <EyeIcon className="size-4" />
                    )}
                  </button>
                </div>
              </Field>
            </FieldGroup>
          </div>

          <SheetFooter className="border-t">
            <Button type="submit" disabled={saving}>
              <Link2Icon />
              {saving ? t("common.saving") : t("botSource.connect")}
            </Button>
            <Button type="button" variant="outline" disabled={saving} onClick={handleClose}>
              {t("common.cancel")}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}

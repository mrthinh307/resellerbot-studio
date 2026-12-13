"use client"

import { type FormEvent, useState } from "react"
import { EyeIcon, EyeOffIcon, Link2Icon } from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"

export type ConnectSourceInput = {
  name: string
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
  onAdd: (source: ConnectSourceInput) => void
}) {
  const { t } = useLocale()
  const [name, setName] = useState("")
  const [apiUrl, setApiUrl] = useState("")
  const [apiKey, setApiKey] = useState("")
  const [showApiKey, setShowApiKey] = useState(false)
  const [error, setError] = useState("")

  function resetForm() {
    setName("")
    setApiUrl("")
    setApiKey("")
    setShowApiKey(false)
    setError("")
  }

  function handleClose() {
    resetForm()
    onClose()
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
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

    onAdd({
      name: trimmedName,
      apiUrl: trimmedUrl,
      apiKey: trimmedKey,
    })
    resetForm()
    onClose()
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) handleClose()
      }}
    >
      <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-md">
        <SheetHeader>
          <SheetTitle>{t("connectSource.title")}</SheetTitle>
          <SheetDescription>
            {t("connectSource.description")}
          </SheetDescription>
        </SheetHeader>

        <form onSubmit={handleSubmit} noValidate className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error ? <AdminNotice error>{error}</AdminNotice> : null}

              <Field>
                <FieldLabel htmlFor="source-name">{t("connectSource.name")}</FieldLabel>
                <Input
                  id="source-name"
                  placeholder={t("connectSource.nameExample")}
                  value={name}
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
            <Button type="submit">
              <Link2Icon />
              {t("botSource.connect")}
            </Button>
            <Button type="button" variant="outline" onClick={handleClose}>
              {t("common.cancel")}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}

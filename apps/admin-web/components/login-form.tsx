"use client"

import { type ComponentProps, type FormEvent, useEffect, useRef, useState } from "react"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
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
import { AdminApiError, adminRequest, jsonRequest } from "@/lib/admin-api"
import type { MessageKey } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

const credentialErrors = new Map<number, MessageKey>([
  [401, "login.invalidCredentials"],
  [403, "login.originNotAllowed"],
  [422, "login.invalidCredentials"],
  [429, "login.rateLimited"],
])

export function LoginForm({ className, ...props }: ComponentProps<"div">) {
  const { t } = useLocale()
  const [error, setError] = useState<MessageKey | null>(null)
  const [pending, setPending] = useState(false)
  const submitting = useRef(false)

  useEffect(() => {
    document.title = `${t("login.title")} | ${t("brand.store")}`
  }, [t])

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return

    const fields = new FormData(event.currentTarget)
    submitting.current = true
    setPending(true)
    setError(null)
    try {
      await adminRequest("/session", jsonRequest("POST", {
        email: fields.get("email"),
        password: fields.get("password"),
      }))
      window.location.replace("/dashboard")
    } catch (failure) {
      const isDisabled =
        failure instanceof AdminApiError &&
        failure.status === 403 &&
        failure.detail === "account_disabled"
      const message = isDisabled
        ? "login.accountDisabled"
        : failure instanceof AdminApiError
          ? credentialErrors.get(failure.status)
          : undefined
      setError(message ?? "login.failed")
      submitting.current = false
      setPending(false)
    }
  }

  return (
    <div className={cn("flex flex-col gap-6", className)} {...props}>
      <Card>
        <CardHeader className="text-center">
          <CardTitle className="text-xl">{t("login.title")}</CardTitle>
          <CardDescription>{t("login.description")}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={signIn}>
            <FieldGroup>
              {error && <AdminNotice error>{t(error)}</AdminNotice>}
              <Field>
                <FieldLabel htmlFor="email">{t("login.email")}</FieldLabel>
                <Input
                  id="email"
                  name="email"
                  type="email"
                  placeholder={t("login.emailPlaceholder")}
                  autoComplete="username"
                  maxLength={254}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="password">{t("login.password")}</FieldLabel>
                <Input
                  id="password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  maxLength={256}
                  required
                />
              </Field>
              <Field>
                <Button type="submit" disabled={pending} size="lg" className="w-full">
                  {pending ? t("login.signingIn") : t("login.signIn")}
                </Button>
              </Field>
            </FieldGroup>
          </form>
        </CardContent>
      </Card>
      <FieldDescription className="px-6 text-center">
        {t("login.managedAccessNote")}
      </FieldDescription>
    </div>
  )
}

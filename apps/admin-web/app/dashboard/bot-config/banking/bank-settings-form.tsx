"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import Link from "next/link"
import {
  CheckIcon,
  CopyIcon,
  EyeIcon,
  EyeOffIcon,
  LandmarkIcon,
  RefreshCwIcon,
  SaveIcon,
  ShieldAlertIcon,
} from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import {
  AdminApiError,
  adminErrorText,
  fetchBankSettings,
  updateBankSettings,
  type BankEnvironment,
  type BankSettings,
} from "@/lib/admin-api"
import { botsPath } from "@/lib/admin-navigation"
import { localeTag } from "@/lib/i18n/locale"

function signInAgain() {
  window.location.replace("/login")
}

export function BankSettingsForm() {
  const { activeBotId } = useAdminSession()
  return <BankSettingsForBot key={activeBotId ?? "none"} botId={activeBotId} />
}

function BankSettingsForBot({ botId }: { botId: number | null }) {
  const { locale, t } = useLocale()
  const { activeBot } = useAdminSession()

  const [serverSettings, setServerSettings] = useState<BankSettings | null>(null)
  const [loading, setLoading] = useState(botId !== null)
  const [loadError, setLoadError] = useState("")
  const [conflictError, setConflictError] = useState(false)
  const [saving, setSaving] = useState(false)

  const [environment, setEnvironment] = useState<BankEnvironment>("test")
  const [bankCode, setBankCode] = useState("")
  const [accountNumber, setAccountNumber] = useState("")
  const [accountName, setAccountName] = useState("")
  const [isEnabled, setIsEnabled] = useState(false)
  const [webhookSecret, setWebhookSecret] = useState("")
  const [clearWebhookSecret, setClearWebhookSecret] = useState(false)
  const [showSecret, setShowSecret] = useState(false)
  const [formError, setFormError] = useState("")
  const [copiedUrl, setCopiedUrl] = useState(false)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [pendingWarningKeys, setPendingWarningKeys] = useState<string[]>([])

  const abortRef = useRef<AbortController | null>(null)
  const savingRef = useRef(false)

  const applyServerSettings = useCallback((settings: BankSettings) => {
    setServerSettings(settings)
    setEnvironment(settings.environment === "live" ? "live" : "test")
    setBankCode(settings.bank_code)
    setAccountNumber(settings.account_number)
    setAccountName(settings.account_name)
    setIsEnabled(settings.is_enabled)
    setWebhookSecret("")
    setClearWebhookSecret(false)
    setShowSecret(false)
    setFormError("")
    setConflictError(false)
  }, [])

  const loadSettings = useCallback(async () => {
    if (botId === null) return
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setLoading(true)
    setLoadError("")
    setWebhookSecret("")
    setClearWebhookSecret(false)
    setShowSecret(false)
    try {
      const data = await fetchBankSettings(botId, controller.signal)
      if (controller.signal.aborted) return
      applyServerSettings(data)
    } catch (failure) {
      if (controller.signal.aborted) return
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      setLoadError(adminErrorText(failure, t))
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false)
      }
    }
  }, [botId, applyServerSettings, t])

  useEffect(() => {
    if (botId === null) return
    const controller = new AbortController()
    abortRef.current = controller
    async function run() {
      try {
        const data = await fetchBankSettings(botId!, controller.signal)
        if (controller.signal.aborted) return
        applyServerSettings(data)
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) {
          signInAgain()
          return
        }
        setLoadError(adminErrorText(failure, t))
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }
    void run()
    return () => {
      controller.abort()
    }
  }, [botId, applyServerSettings, t])

  if (botId === null) {
    return (
      <AdminNotice>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span>{t("botConfig.noActiveBot")}</span>
          <Link href={botsPath} className={buttonVariants({ variant: "outline", size: "sm" })}>
            {t("bots.goToBots")}
          </Link>
        </div>
      </AdminNotice>
    )
  }

  if (loading) {
    return (
      <div className="flex flex-col gap-6">
        <Skeleton className="h-32 w-full rounded-xl" />
        <Skeleton className="h-96 w-full rounded-xl" />
      </div>
    )
  }

  if (loadError || !serverSettings) {
    return (
      <AdminNotice error>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span>{loadError || t("banking.loadFailed")}</span>
          <Button size="sm" variant="outline" onClick={() => void loadSettings()}>
            <RefreshCwIcon aria-hidden="true" />
            {t("common.tryAgain")}
          </Button>
        </div>
      </AdminNotice>
    )
  }

  const trimmedBankCode = bankCode.trim().toUpperCase()
  const trimmedAccountNumber = accountNumber.trim()
  const trimmedAccountName = accountName.trim()
  const trimmedSecret = webhookSecret.trim()

  const isDirty =
    environment !== serverSettings.environment ||
    trimmedBankCode !== serverSettings.bank_code ||
    trimmedAccountNumber !== serverSettings.account_number ||
    trimmedAccountName !== serverSettings.account_name ||
    isEnabled !== serverSettings.is_enabled ||
    trimmedSecret.length > 0 ||
    clearWebhookSecret

  const envItems = [
    { value: "test", label: t("banking.envTest") },
    { value: "live", label: t("banking.envLive") },
  ]

  function validateForm(): string | null {
    if (isEnabled) {
      if (!trimmedBankCode) return t("banking.bankCodeRequired")
      if (!trimmedAccountNumber) return t("banking.accountNumberRequired")
      if (!trimmedAccountName) return t("banking.accountNameRequired")
      if (!serverSettings?.has_webhook_secret && !trimmedSecret) {
        return t("banking.secretRequiredWhenEnabled")
      }
      if (clearWebhookSecret && !trimmedSecret) {
        return t("banking.secretRequiredWhenEnabled")
      }
    }
    if (trimmedAccountNumber && !/^[0-9A-Za-z-]+$/.test(trimmedAccountNumber)) {
      return t("banking.invalidAccountNumber")
    }
    return null
  }

  function computeWarnings(): string[] {
    if (!serverSettings) return []
    const warnings: string[] = []
    if (trimmedSecret.length > 0 || clearWebhookSecret) {
      warnings.push(
        clearWebhookSecret && !trimmedSecret
          ? t("banking.warnClearSecret")
          : t("banking.warnRotateSecret"),
      )
    }
    if (
      trimmedBankCode !== serverSettings.bank_code ||
      trimmedAccountNumber !== serverSettings.account_number
    ) {
      if (serverSettings.account_number) {
        warnings.push(t("banking.warnAccountChanged"))
      }
    }
    if (environment !== serverSettings.environment) {
      warnings.push(t("banking.warnEnvChanged"))
    }
    if (serverSettings.is_enabled && !isEnabled) {
      warnings.push(t("banking.warnDisableReceiving"))
    }
    return warnings
  }

  function handleSaveClick() {
    setFormError("")
    const validationError = validateForm()
    if (validationError) {
      setFormError(validationError)
      return
    }
    const warnings = computeWarnings()
    if (warnings.length > 0) {
      setPendingWarningKeys(warnings)
      setConfirmOpen(true)
      return
    }
    void performSave()
  }

  async function performSave() {
    if (savingRef.current || !serverSettings || botId === null) return
    savingRef.current = true
    setSaving(true)
    setConfirmOpen(false)
    setFormError("")
    setConflictError(false)

    const payload = {
      expected_version: serverSettings.version,
      environment,
      bank_code: trimmedBankCode,
      account_number: trimmedAccountNumber,
      account_name: trimmedAccountName,
      is_enabled: isEnabled,
      ...(trimmedSecret ? { webhook_secret: trimmedSecret } : {}),
      ...(clearWebhookSecret && !trimmedSecret ? { clear_webhook_secret: true } : {}),
    }

    try {
      const updated = await updateBankSettings(botId, payload)
      applyServerSettings(updated)
      toast.success(t("banking.savedToast"))
    } catch (failure) {
      setWebhookSecret("")
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      if (failure instanceof AdminApiError && failure.status === 409) {
        if (failure.detail === "bank_account_in_use") {
          setFormError(t("api.bankAccountInUse"))
        } else {
          setConflictError(true)
          setFormError(t("banking.conflictDescription"))
          toast.error(t("api.versionConflict"))
        }
      } else {
        setFormError(adminErrorText(failure, t))
      }
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }

  async function copyWebhookUrl() {
    if (!serverSettings?.webhook_url) return
    try {
      await navigator.clipboard.writeText(serverSettings.webhook_url)
      setCopiedUrl(true)
      toast.success(t("banking.webhookCopied"))
      window.setTimeout(() => setCopiedUrl(false), 2000)
    } catch {
      toast.error(t("banking.copyFailed"))
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardContent className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border bg-muted/60 text-foreground">
              <LandmarkIcon className="size-5" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="font-heading text-lg font-semibold tracking-tight text-foreground">
                  {t("banking.title")}
                </h1>
                {activeBot ? <Badge variant="outline">{activeBot.name}</Badge> : null}
                <Badge variant={serverSettings.is_enabled ? "secondary" : "outline"}>
                  {serverSettings.is_enabled ? t("banking.statusEnabled") : t("banking.statusDisabled")}
                </Badge>
                <Badge variant="outline" className="uppercase">
                  {serverSettings.provider}
                </Badge>
              </div>
              <p className="text-sm text-muted-foreground">{t("banking.description")}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={saving}
              onClick={() => void loadSettings()}
            >
              <RefreshCwIcon aria-hidden="true" />
              {t("banking.reload")}
            </Button>
            <Button
              size="sm"
              disabled={saving || !isDirty}
              onClick={handleSaveClick}
            >
              <SaveIcon aria-hidden="true" />
              {saving ? t("common.saving") : t("banking.save")}
            </Button>
          </div>
        </CardContent>
      </Card>

      {conflictError ? (
        <AdminNotice error>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{t("banking.conflictDescription")}</span>
            <Button size="sm" variant="outline" onClick={() => void loadSettings()}>
              <RefreshCwIcon aria-hidden="true" />
              {t("banking.reload")}
            </Button>
          </div>
        </AdminNotice>
      ) : null}

      <Card>
        <CardHeader className="border-b">
          <CardTitle>{t("banking.accountCardTitle")}</CardTitle>
          <CardDescription>{t("banking.accountCardDescription")}</CardDescription>
        </CardHeader>

        <CardContent className="flex flex-col gap-6 pt-6">
          {formError && !conflictError ? <AdminNotice error>{formError}</AdminNotice> : null}

          <div className="flex items-center justify-between gap-4 rounded-lg border px-4 py-3.5">
            <div className="flex flex-col gap-0.5">
              <Label htmlFor="banking-enabled" className="cursor-pointer leading-snug">
                {t("banking.enableLabel")}
              </Label>
              <p className="text-xs leading-relaxed text-muted-foreground">
                {t("banking.enableDescription")}
              </p>
            </div>
            <Switch
              id="banking-enabled"
              checked={isEnabled}
              disabled={saving}
              onCheckedChange={setIsEnabled}
            />
          </div>

          <FieldGroup>
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              <Field>
                <FieldLabel htmlFor="banking-environment">{t("banking.environment")}</FieldLabel>
                <Select
                  value={environment}
                  items={envItems}
                  disabled={saving}
                  onValueChange={(value) => {
                    if (value === "test" || value === "live") setEnvironment(value)
                  }}
                >
                  <SelectTrigger id="banking-environment" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {envItems.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
                <FieldDescription>{t("banking.environmentHint")}</FieldDescription>
              </Field>

              <Field>
                <FieldLabel htmlFor="banking-code">{t("banking.bankCode")}</FieldLabel>
                <Input
                  id="banking-code"
                  value={bankCode}
                  disabled={saving}
                  placeholder={t("banking.bankCodePlaceholder")}
                  maxLength={32}
                  onChange={(event) => setBankCode(event.target.value)}
                />
                <FieldDescription>{t("banking.bankCodeHint")}</FieldDescription>
              </Field>
            </div>

            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              <Field>
                <FieldLabel htmlFor="banking-account-number">{t("banking.accountNumber")}</FieldLabel>
                <Input
                  id="banking-account-number"
                  type="text"
                  inputMode="numeric"
                  className="font-mono"
                  value={accountNumber}
                  disabled={saving}
                  placeholder={t("banking.accountNumberPlaceholder")}
                  maxLength={64}
                  onChange={(event) => setAccountNumber(event.target.value)}
                />
                <FieldDescription>{t("banking.accountNumberHint")}</FieldDescription>
              </Field>

              <Field>
                <FieldLabel htmlFor="banking-account-name">{t("banking.accountName")}</FieldLabel>
                <Input
                  id="banking-account-name"
                  value={accountName}
                  disabled={saving}
                  placeholder={t("banking.accountNamePlaceholder")}
                  maxLength={120}
                  onChange={(event) => setAccountName(event.target.value)}
                />
                <FieldDescription>{t("banking.accountNameHint")}</FieldDescription>
              </Field>
            </div>

            <Separator />

            <Field>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <FieldLabel htmlFor="banking-webhook-url">{t("banking.webhookUrl")}</FieldLabel>
                <Badge variant="outline">{t("banking.readOnly")}</Badge>
              </div>
              <div className="flex items-center gap-2">
                <Input
                  id="banking-webhook-url"
                  readOnly
                  value={serverSettings.webhook_url ?? ""}
                  placeholder={t("banking.webhookUrlUnavailable")}
                  className="flex-1 bg-muted/40 font-mono text-xs"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!serverSettings.webhook_url}
                  onClick={() => void copyWebhookUrl()}
                >
                  {copiedUrl ? <CheckIcon aria-hidden="true" /> : <CopyIcon aria-hidden="true" />}
                  {t(copiedUrl ? "banking.copied" : "banking.copy")}
                </Button>
              </div>
              <FieldDescription>{t("banking.webhookUrlHint")}</FieldDescription>
            </Field>

            <Field>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <FieldLabel htmlFor="banking-webhook-secret">{t("banking.webhookSecret")}</FieldLabel>
                <Badge variant={serverSettings.has_webhook_secret ? "secondary" : "outline"}>
                  {serverSettings.has_webhook_secret
                    ? t("banking.secretConfigured")
                    : t("banking.secretMissing")}
                </Badge>
              </div>
              <div className="relative">
                <Input
                  id="banking-webhook-secret"
                  type={showSecret ? "text" : "password"}
                  autoComplete="off"
                  value={webhookSecret}
                  disabled={saving}
                  placeholder={
                    serverSettings.has_webhook_secret
                      ? t("banking.secretKeepPlaceholder")
                      : t("banking.secretEnterPlaceholder")
                  }
                  maxLength={512}
                  className="pr-9 font-mono"
                  onChange={(event) => {
                    setWebhookSecret(event.target.value)
                    if (event.target.value.trim()) setClearWebhookSecret(false)
                  }}
                />
                <button
                  type="button"
                  aria-label={t(showSecret ? "common.hide" : "common.show") + " webhook secret"}
                  onClick={() => setShowSecret((prev) => !prev)}
                  className="absolute inset-y-0 right-0 flex items-center px-2.5 text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none"
                >
                  {showSecret ? <EyeOffIcon className="size-4" /> : <EyeIcon className="size-4" />}
                </button>
              </div>
              <FieldDescription>{t("banking.webhookSecretHint")}</FieldDescription>
              {serverSettings.has_webhook_secret ? (
                <label className="mt-1 flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
                  <Checkbox
                    checked={clearWebhookSecret}
                    disabled={saving || trimmedSecret.length > 0}
                    onCheckedChange={(checked) => setClearWebhookSecret(Boolean(checked))}
                  />
                  <span>{t("banking.clearSecretLabel")}</span>
                </label>
              ) : null}
            </Field>
          </FieldGroup>
        </CardContent>

        <CardFooter className="flex flex-wrap items-center justify-between gap-3 border-t text-xs text-muted-foreground">
          <span>
            {t("banking.versionInfo", {
              version: serverSettings.version,
              updatedAt: serverSettings.updated_at
                ? new Date(serverSettings.updated_at).toLocaleString(localeTag(locale))
                : t("banking.neverUpdated"),
            })}
          </span>
          <Button size="sm" disabled={saving || !isDirty} onClick={handleSaveClick}>
            <SaveIcon aria-hidden="true" />
            {saving ? t("common.saving") : t("banking.save")}
          </Button>
        </CardFooter>
      </Card>

      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle className="flex items-center gap-2">
              <ShieldAlertIcon className="size-4 text-amber-600 dark:text-amber-400" aria-hidden="true" />
              {t("banking.confirmTitle")}
            </AlertDialogTitle>
            <AlertDialogDescription>{t("banking.confirmDescription")}</AlertDialogDescription>
          </AlertDialogHeader>
          <ul className="list-disc space-y-1 pl-5 text-sm text-foreground">
            {pendingWarningKeys.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={saving}>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction disabled={saving} onClick={() => void performSave()}>
              {saving ? t("common.saving") : t("banking.confirmSave")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

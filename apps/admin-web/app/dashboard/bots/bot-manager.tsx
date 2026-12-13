"use client"

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react"
import {
  BotIcon,
  CheckCircle2Icon,
  ExternalLinkIcon,
  EyeIcon,
  EyeOffIcon,
  PencilIcon,
  PlusIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  Trash2Icon,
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
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { StatusFilter } from "@/components/status-filter"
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
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  AdminApiError,
  adminErrorText,
  adminRequest,
  jsonRequest,
  type BotItem,
  type BotStatus,
  type TenantItem,
} from "@/lib/admin-api"

type BotListingState =
  | { status: "loading" }
  | { status: "failed"; message: string }
  | { status: "ready"; items: BotItem[] }

const BOTFATHER_URL = "https://t.me/BotFather"

function BotFatherLink({ className = "" }: { className?: string }) {
  return (
    <a
      href={BOTFATHER_URL}
      target="_blank"
      rel="noopener noreferrer"
      className={`inline-flex items-center gap-0.5 font-medium text-primary underline underline-offset-4 hover:text-primary/80 ${className}`}
    >
      @BotFather
      <ExternalLinkIcon className="size-3" />
    </a>
  )
}

function toSlug(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64)
}

function statusBadgeVariant(status: BotStatus): "default" | "secondary" | "destructive" | "outline" {
  if (status === "active") return "default"
  if (status === "error") return "destructive"
  if (status === "paused") return "outline"
  return "secondary"
}

function statusTranslationKey(status: BotStatus) {
  if (status === "active") return "bots.status.active" as const
  if (status === "paused") return "bots.status.paused" as const
  if (status === "error") return "bots.status.error" as const
  return "bots.status.draft" as const
}

function BotFormSheet({
  bot,
  tenants,
  isSuperAdmin,
  onClose,
  onSaved,
}: {
  bot: BotItem | null
  tenants: TenantItem[]
  isSuperAdmin: boolean
  onClose: () => void
  onSaved: () => Promise<void>
}) {
  const { t } = useLocale()
  const [name, setName] = useState(bot?.name ?? "")
  const [slug, setSlug] = useState(bot?.slug ?? "")
  const [slugEdited, setSlugEdited] = useState(Boolean(bot))
  const [tenantId, setTenantId] = useState<string>(String(bot?.tenant_id ?? tenants[0]?.id ?? 1))
  const [botToken, setBotToken] = useState("")
  const [showBotToken, setShowBotToken] = useState(false)
  const [clearToken, setClearToken] = useState(false)
  const [ownerTelegramId, setOwnerTelegramId] = useState(
    bot?.owner_telegram_id ? String(bot.owner_telegram_id) : "",
  )
  const [status, setStatus] = useState<"draft" | "active" | "paused">(
    bot && bot.status !== "error" ? bot.status : "draft",
  )
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)

  function handleNameChange(nextName: string) {
    setName(nextName)
    if (!bot && !slugEdited) {
      setSlug(toSlug(nextName))
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return

    const trimmedName = name.trim()
    const trimmedSlug = slug.trim().toLowerCase()
    if (!trimmedName || (!bot && !trimmedSlug)) {
      setError(t("api.validationError"))
      return
    }

    const parsedOwnerId = ownerTelegramId.trim() ? Number(ownerTelegramId.trim()) : null
    if (
      parsedOwnerId !== null &&
      (!Number.isSafeInteger(parsedOwnerId) || parsedOwnerId <= 0)
    ) {
      setError(t("api.validationError"))
      return
    }

    submitting.current = true
    setSaving(true)
    setError("")
    try {
      if (bot) {
        await adminRequest(
          `/bots/${bot.id}`,
          jsonRequest("PUT", {
            name: trimmedName,
            owner_telegram_id: parsedOwnerId,
            status,
            bot_token: clearToken ? null : botToken.trim() || null,
            clear_token: clearToken,
          }),
        )
        toast.success(t("bots.savedToast"))
      } else {
        await adminRequest(
          "/bots",
          jsonRequest("POST", {
            name: trimmedName,
            slug: trimmedSlug,
            bot_token: botToken.trim() || null,
            owner_telegram_id: parsedOwnerId,
            status,
            ...(isSuperAdmin ? { tenant_id: Number(tenantId) } : {}),
          }),
        )
        toast.success(t("bots.createdToast"))
      }
      await onSaved()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        window.location.replace("/login")
        return
      }
      setError(adminErrorText(failure, t))
    } finally {
      submitting.current = false
      setSaving(false)
    }
  }

  const statusOptions = [
    { value: "draft", label: t("bots.status.draft") },
    { value: "active", label: t("bots.status.active") },
    { value: "paused", label: t("bots.status.paused") },
  ]

  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open && !submitting.current) onClose()
      }}
    >
      <SheetContent
        className="data-[side=right]:w-full sm:data-[side=right]:max-w-md"
        showCloseButton={!saving}
      >
        <SheetHeader>
          <SheetTitle>{bot ? t("bots.edit") : t("bots.add")}</SheetTitle>
          <SheetDescription>
            {bot ? (
              t("bots.editDescription")
            ) : (
              <>
                {t("bots.createDescriptionPrefix")} <BotFatherLink />{" "}
                {t("bots.createDescriptionSuffix")}
              </>
            )}
          </SheetDescription>
        </SheetHeader>
        <form onSubmit={handleSubmit} autoComplete="off" className="flex min-h-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error && <AdminNotice error>{error}</AdminNotice>}
              <Field>
                <FieldLabel htmlFor="bot-name">{t("bots.name")}</FieldLabel>
                <Input
                  id="bot-name"
                  maxLength={120}
                  value={name}
                  onChange={(event) => handleNameChange(event.target.value)}
                  required
                />
              </Field>
              {!bot && (
                <Field>
                  <FieldLabel htmlFor="bot-slug">{t("bots.slug")}</FieldLabel>
                  <Input
                    id="bot-slug"
                    maxLength={64}
                    value={slug}
                    onChange={(event) => {
                      setSlugEdited(true)
                      setSlug(event.target.value)
                    }}
                    required
                  />
                  <FieldDescription>{t("bots.slugHint")}</FieldDescription>
                </Field>
              )}
              {!bot && isSuperAdmin && tenants.length > 0 && (
                <Field>
                  <FieldLabel htmlFor="bot-tenant">{t("bots.tenant")}</FieldLabel>
                  <Select
                    value={tenantId}
                    items={tenants.map(tenant => ({ value: String(tenant.id), label: `${tenant.name} (${tenant.slug})` }))}
                    onValueChange={(value) => {
                      if (value) setTenantId(value)
                    }}
                  >
                    <SelectTrigger id="bot-tenant">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {tenants.map((tenant) => (
                          <SelectItem key={tenant.id} value={String(tenant.id)}>
                            {tenant.name} ({tenant.slug})
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </Field>
              )}
              <div className="rounded-lg border bg-muted/40 p-3 text-xs leading-relaxed">
                <div className="flex flex-wrap items-center justify-between gap-2 font-medium text-foreground">
                  <span>
                    {t("bots.botFatherGuideTitle")} <BotFatherLink />
                  </span>
                  <a
                    href={BOTFATHER_URL}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-md border bg-background px-2 py-0.5 text-[11px] font-medium text-primary transition-colors hover:bg-muted"
                  >
                    {t("bots.botFatherOpen")}
                    <ExternalLinkIcon className="size-3" />
                  </a>
                </div>
                <ol className="mt-2 list-decimal space-y-1 pl-4 text-muted-foreground">
                  <li>
                    {t("bots.botFatherStep1Prefix")} <BotFatherLink />{" "}
                    {t("bots.botFatherStep1Suffix")}
                  </li>
                  <li>{t("bots.botFatherStep2")}</li>
                  <li>{t("bots.botFatherStep3")}</li>
                  <li>{t("bots.botFatherStep4")}</li>
                </ol>
              </div>
              <Field>
                <FieldLabel htmlFor="bot-token-input">{t("bots.token")}</FieldLabel>
                <div className="relative">
                  <Input
                    id="bot-token-input"
                    name="telegram_bot_token"
                    type={showBotToken ? "text" : "password"}
                    autoComplete="new-password"
                    placeholder={t("bots.tokenPlaceholder")}
                    value={botToken}
                    disabled={clearToken}
                    className="pr-9"
                    onChange={(event) => setBotToken(event.target.value)}
                  />
                  <button
                    type="button"
                    aria-label={t(showBotToken ? "common.hide" : "common.show") + " BOT_TOKEN"}
                    onClick={() => setShowBotToken((prev) => !prev)}
                    className="absolute inset-y-0 right-0 flex items-center px-2.5 text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none"
                  >
                    {showBotToken ? (
                      <EyeOffIcon className="size-4" />
                    ) : (
                      <EyeIcon className="size-4" />
                    )}
                  </button>
                </div>
                {bot?.has_token && (
                  <FieldDescription>
                    {bot.token_masked ? `${bot.token_masked} · ` : ""}
                    {t("bots.tokenKeepHint")}
                  </FieldDescription>
                )}
              </Field>
              {bot?.has_token && (
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="clear-bot-token"
                    checked={clearToken}
                    onCheckedChange={(checked) => setClearToken(checked === true)}
                  />
                  <label htmlFor="clear-bot-token" className="text-sm text-muted-foreground">
                    {t("bots.clearToken")}
                  </label>
                </div>
              )}
              <Field>
                <FieldLabel htmlFor="bot-owner-id">{t("bots.ownerTelegramId")}</FieldLabel>
                <Input
                  id="bot-owner-id"
                  name="telegram_owner_numeric_id"
                  type="text"
                  inputMode="numeric"
                  autoComplete="off"
                  placeholder={t("bots.ownerTelegramIdPlaceholder")}
                  value={ownerTelegramId}
                  onChange={(event) => setOwnerTelegramId(event.target.value)}
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="bot-status">{t("common.status")}</FieldLabel>
                <Select
                  value={status}
                  items={statusOptions}
                  onValueChange={(value) => {
                    if (value === "draft" || value === "active" || value === "paused") {
                      setStatus(value)
                    }
                  }}
                >
                  <SelectTrigger id="bot-status">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {statusOptions.map((option) => (
                        <SelectItem key={option.value} value={option.value}>
                          {option.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
            </FieldGroup>
          </div>
          <SheetFooter className="border-t">
            <Button type="button" variant="outline" disabled={saving} onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? t("common.saving") : t("common.save")}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}

export function BotManager() {
  const { t } = useLocale()
  const { user, activeBotId, refreshSession } = useAdminSession()
  const isSuperAdmin = user.role === "super_admin"

  const [listing, setListing] = useState<BotListingState>({ status: "loading" })
  const [tenants, setTenants] = useState<TenantItem[]>([])
  const [editor, setEditor] = useState<BotItem | "new" | null>(null)
  const [deleting, setDeleting] = useState<BotItem | null>(null)
  const [verifyingId, setVerifyingId] = useState<number | null>(null)
  const [deletePending, setDeletePending] = useState(false)
  const [refreshTick, setRefreshTick] = useState(0)
  const [statusFilter, setStatusFilter] = useState("all")
  const items = listing.status === "ready" ? listing.items : []
  const filteredItems = items.filter(item => statusFilter === "all" || item.status === statusFilter)
  const statusOptions = [
    { value: "all", label: t("common.all"), count: items.length },
    { value: "draft", label: t("bots.status.draft"), count: items.filter(item => item.status === "draft").length },
    { value: "active", label: t("bots.status.active"), count: items.filter(item => item.status === "active").length },
    { value: "paused", label: t("bots.status.paused"), count: items.filter(item => item.status === "paused").length },
    { value: "error", label: t("bots.status.error"), count: items.filter(item => item.status === "error").length },
  ]

  const reload = useCallback(() => {
    setRefreshTick((tick) => tick + 1)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const [bots, tenantRows] = await Promise.all([
          adminRequest<BotItem[]>("/bots", { signal: controller.signal }),
          isSuperAdmin
            ? adminRequest<TenantItem[]>("/platform/tenants", { signal: controller.signal }).catch(
                () => [],
              )
            : Promise.resolve([]),
        ])
        if (controller.signal.aborted) return
        setTenants(tenantRows)
        setListing({ status: "ready", items: bots })
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) {
          window.location.replace("/login")
          return
        }
        setListing({ status: "failed", message: adminErrorText(failure, t) })
      }
    }
    void load()
    return () => controller.abort()
  }, [isSuperAdmin, refreshTick, t])

  async function handleVerifyToken(bot: BotItem) {
    if (verifyingId !== null) return
    setVerifyingId(bot.id)
    try {
      const updated = await adminRequest<BotItem>(`/bots/${bot.id}/verify-token`, {
        method: "POST",
      })
      toast.success(
        t("bots.verifiedToast", { username: updated.telegram_username ?? updated.name }),
      )
      await refreshSession()
      reload()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        window.location.replace("/login")
        return
      }
      toast.error(adminErrorText(failure, t))
    } finally {
      setVerifyingId(null)
    }
  }

  async function confirmDelete() {
    if (!deleting || deletePending) return
    setDeletePending(true)
    try {
      await adminRequest(`/bots/${deleting.id}`, { method: "DELETE" })
      toast.success(t("bots.deletedToast"))
      setDeleting(null)
      await refreshSession()
      reload()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        window.location.replace("/login")
        return
      }
      toast.error(adminErrorText(failure, t))
    } finally {
      setDeletePending(false)
    }
  }

  return (
    <div className="flex flex-col gap-6 px-4 py-4 md:py-6 lg:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <StatusFilter value={statusFilter} onValueChange={setStatusFilter} options={statusOptions} label={t("common.status")} />
        <Button onClick={() => setEditor("new")}>
          <PlusIcon />
          {t("bots.add")}
        </Button>
      </div>

      {listing.status === "loading" && (
        <div className="space-y-2 rounded-lg border p-4">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      )}

      {listing.status === "failed" && (
        <div className="flex flex-col gap-3">
          <AdminNotice error>{listing.message}</AdminNotice>
          <div>
            <Button variant="outline" onClick={reload}>
              <RefreshCwIcon />
              {t("bots.retry")}
            </Button>
          </div>
        </div>
      )}

      {listing.status === "ready" && listing.items.length === 0 && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed p-10 text-center">
          <BotIcon className="size-8 text-muted-foreground" />
          <p className="max-w-md text-sm text-muted-foreground">{t("bots.empty")}</p>
          <Button onClick={() => setEditor("new")}>
            <PlusIcon />
            {t("bots.add")}
          </Button>
        </div>
      )}

      {listing.status === "ready" && listing.items.length > 0 && (
        <div className="overflow-hidden rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("bots.name")}</TableHead>
                {isSuperAdmin && <TableHead>{t("bots.tenant")}</TableHead>}
                <TableHead>{t("bots.telegram")}</TableHead>
                <TableHead>{t("bots.token")}</TableHead>
                <TableHead>{t("bots.catalog")}</TableHead>
                <TableHead>{t("common.status")}</TableHead>
                <TableHead className="text-right">{t("common.actions")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {filteredItems.length === 0 && (
                <TableRow>
                  <TableCell colSpan={isSuperAdmin ? 7 : 6} className="h-24 text-center">
                    {t("common.noResults")}
                  </TableCell>
                </TableRow>
              )}
              {filteredItems.map((bot) => {
                const isVerifying = verifyingId === bot.id
                const isActiveSelection = bot.id === activeBotId
                return (
                  <TableRow key={bot.id}>
                    <TableCell>
                      <div className="flex items-center gap-2">
                        <span className="font-medium">{bot.name}</span>
                        {isActiveSelection && (
                          <Badge variant="outline" className="text-xs">
                            {t("common.current")}
                          </Badge>
                        )}
                      </div>
                      <div className="text-xs text-muted-foreground">{bot.slug}</div>
                    </TableCell>
                    {isSuperAdmin && (
                      <TableCell className="text-sm text-muted-foreground">
                        {bot.tenant_name}
                      </TableCell>
                    )}
                    <TableCell>
                      {bot.telegram_username ? (
                        <div className="flex items-center gap-1.5 text-sm">
                          <CheckCircle2Icon className="size-4 text-emerald-500" />
                          <span>@{bot.telegram_username}</span>
                        </div>
                      ) : (
                        <Badge variant="secondary">{t("bots.unverified")}</Badge>
                      )}
                    </TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {bot.token_masked ?? "—"}
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {t("bots.catalogCounts", {
                        categories: bot.category_count,
                        products: bot.product_count,
                      })}
                    </TableCell>
                    <TableCell>
                      <Badge variant={statusBadgeVariant(bot.status)}>
                        {t(statusTranslationKey(bot.status))}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex justify-end gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={!bot.has_token || isVerifying}
                          onClick={() => handleVerifyToken(bot)}
                        >
                          <ShieldCheckIcon />
                          {isVerifying ? t("bots.verifying") : t("bots.verifyToken")}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setEditor(bot)}
                        >
                          <PencilIcon />
                          {t("common.edit")}
                        </Button>
                        {bot.id !== 1 && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="border-destructive/30 text-destructive hover:bg-destructive/10 hover:text-destructive"
                            onClick={() => setDeleting(bot)}
                          >
                            <Trash2Icon />
                            {t("common.delete")}
                          </Button>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </div>
      )}

      {editor !== null && (
        <BotFormSheet
          bot={editor === "new" ? null : editor}
          tenants={tenants}
          isSuperAdmin={isSuperAdmin}
          onClose={() => setEditor(null)}
          onSaved={async () => {
            setEditor(null)
            await refreshSession()
            reload()
          }}
        />
      )}

      <AlertDialog
        open={deleting !== null}
        onOpenChange={(open) => {
          if (!open && !deletePending) setDeleting(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("bots.deleteTitle", { name: deleting?.name ?? "" })}
            </AlertDialogTitle>
            <AlertDialogDescription>{t("bots.deleteDescription")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deletePending}>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={deletePending} onClick={confirmDelete}>
              {deletePending ? t("categories.bulkDeleting") : t("common.delete")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

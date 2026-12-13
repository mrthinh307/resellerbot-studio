"use client"

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react"
import {
  Building2Icon,
  KeyRoundIcon,
  PencilIcon,
  PlusIcon,
  RefreshCwIcon,
  UserPlusIcon,
  UsersIcon,
} from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
import { Separator } from "@/components/ui/separator"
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
  type PlatformUserItem,
  type TenantItem,
  type TenantStatus,
} from "@/lib/admin-api"

type TenantListingState =
  | { status: "loading" }
  | { status: "failed"; message: string }
  | { status: "ready"; items: TenantItem[] }

function toSlug(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64)
}

function CreateTenantSheet({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: () => void
}) {
  const { t } = useLocale()
  const [name, setName] = useState("")
  const [slug, setSlug] = useState("")
  const [slugEdited, setSlugEdited] = useState(false)
  const [maxBots, setMaxBots] = useState("3")
  const [ownerDisplayName, setOwnerDisplayName] = useState("")
  const [ownerEmail, setOwnerEmail] = useState("")
  const [ownerPassword, setOwnerPassword] = useState("")
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)

  function handleNameChange(nextName: string) {
    setName(nextName)
    if (!slugEdited) {
      setSlug(toSlug(nextName))
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return

    const parsedMaxBots = Number(maxBots)
    if (!Number.isSafeInteger(parsedMaxBots) || parsedMaxBots < 1 || parsedMaxBots > 100) {
      setError(t("api.validationError"))
      return
    }
    if (ownerPassword.length < 8) {
      setError(t("password.minLength"))
      return
    }

    submitting.current = true
    setSaving(true)
    setError("")
    try {
      await adminRequest(
        "/platform/tenants",
        jsonRequest("POST", {
          name: name.trim(),
          slug: slug.trim().toLowerCase(),
          max_bots: parsedMaxBots,
          owner_display_name: ownerDisplayName.trim(),
          owner_email: ownerEmail.trim().toLowerCase(),
          owner_password: ownerPassword,
        }),
      )
      toast.success(t("tenants.createdToast"))
      onCreated()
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
          <SheetTitle>{t("tenants.add")}</SheetTitle>
          <SheetDescription>{t("tenants.createDescription")}</SheetDescription>
        </SheetHeader>
        <form onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error && <AdminNotice error>{error}</AdminNotice>}
              <Field>
                <FieldLabel htmlFor="tenant-name">{t("tenants.name")}</FieldLabel>
                <Input
                  id="tenant-name"
                  maxLength={120}
                  value={name}
                  onChange={(event) => handleNameChange(event.target.value)}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="tenant-slug">{t("tenants.slug")}</FieldLabel>
                <Input
                  id="tenant-slug"
                  maxLength={64}
                  value={slug}
                  onChange={(event) => {
                    setSlugEdited(true)
                    setSlug(event.target.value)
                  }}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="tenant-max-bots">{t("tenants.maxBots")}</FieldLabel>
                <Input
                  id="tenant-max-bots"
                  type="number"
                  min={1}
                  max={100}
                  value={maxBots}
                  onChange={(event) => setMaxBots(event.target.value)}
                  required
                />
              </Field>
              <Separator />
              <Field>
                <FieldLabel htmlFor="owner-display-name">{t("tenants.ownerDisplayName")}</FieldLabel>
                <Input
                  id="owner-display-name"
                  maxLength={120}
                  value={ownerDisplayName}
                  onChange={(event) => setOwnerDisplayName(event.target.value)}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="owner-email">{t("login.email")}</FieldLabel>
                <Input
                  id="owner-email"
                  type="email"
                  maxLength={254}
                  value={ownerEmail}
                  onChange={(event) => setOwnerEmail(event.target.value)}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="owner-password">{t("tenants.ownerPassword")}</FieldLabel>
                <Input
                  id="owner-password"
                  type="password"
                  minLength={8}
                  value={ownerPassword}
                  onChange={(event) => setOwnerPassword(event.target.value)}
                  required
                />
                <FieldDescription>{t("tenants.ownerPasswordHint")}</FieldDescription>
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

function EditTenantSheet({
  tenant,
  onClose,
  onSaved,
}: {
  tenant: TenantItem
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useLocale()
  const [name, setName] = useState(tenant.name)
  const [maxBots, setMaxBots] = useState(String(tenant.max_bots))
  const [status, setStatus] = useState<TenantStatus>(tenant.status)
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return

    const parsedMaxBots = Number(maxBots)
    if (!Number.isSafeInteger(parsedMaxBots) || parsedMaxBots < 1 || parsedMaxBots > 100) {
      setError(t("api.validationError"))
      return
    }

    submitting.current = true
    setSaving(true)
    setError("")
    try {
      await adminRequest(
        `/platform/tenants/${tenant.id}`,
        jsonRequest("PUT", {
          name: name.trim(),
          max_bots: parsedMaxBots,
          status,
        }),
      )
      toast.success(t("tenants.savedToast"))
      onSaved()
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
          <SheetTitle>{t("tenants.edit")}</SheetTitle>
          <SheetDescription>{t("tenants.editDescription")}</SheetDescription>
        </SheetHeader>
        <form onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {error && <AdminNotice error>{error}</AdminNotice>}
              <Field>
                <FieldLabel htmlFor="edit-tenant-name">{t("tenants.name")}</FieldLabel>
                <Input
                  id="edit-tenant-name"
                  maxLength={120}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="edit-tenant-max-bots">{t("tenants.maxBots")}</FieldLabel>
                <Input
                  id="edit-tenant-max-bots"
                  type="number"
                  min={1}
                  max={100}
                  value={maxBots}
                  onChange={(event) => setMaxBots(event.target.value)}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="edit-tenant-status">{t("common.status")}</FieldLabel>
                <Select
                  value={status}
                  items={[
                    { value: "active", label: t("tenants.status.active") },
                    { value: "suspended", label: t("tenants.status.suspended") },
                  ]}
                  onValueChange={(value) => {
                    if (value === "active" || value === "suspended") setStatus(value)
                  }}
                >
                  <SelectTrigger id="edit-tenant-status">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      <SelectItem value="active">{t("tenants.status.active")}</SelectItem>
                      <SelectItem value="suspended">{t("tenants.status.suspended")}</SelectItem>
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

function TenantUsersSheet({
  tenant,
  onClose,
  onUpdated,
}: {
  tenant: TenantItem
  onClose: () => void
  onUpdated: () => void
}) {
  const { t } = useLocale()
  const [displayName, setDisplayName] = useState("")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [resetUser, setResetUser] = useState<PlatformUserItem | null>(null)
  const [resetPasswordValue, setResetPasswordValue] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)

  async function handleAddUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (password.length < 8) {
      setError(t("password.minLength"))
      return
    }
    setBusy(true)
    setError("")
    try {
      await adminRequest(
        `/platform/tenants/${tenant.id}/users`,
        jsonRequest("POST", {
          display_name: displayName.trim(),
          email: email.trim().toLowerCase(),
          password,
        }),
      )
      toast.success(t("tenants.userCreatedToast"))
      setDisplayName("")
      setEmail("")
      setPassword("")
      onUpdated()
    } catch (failure) {
      setError(adminErrorText(failure, t))
    } finally {
      setBusy(false)
    }
  }

  async function toggleUserActive(target: PlatformUserItem) {
    if (busy) return
    setBusy(true)
    setError("")
    try {
      await adminRequest(
        `/platform/users/${target.id}`,
        jsonRequest("PUT", { is_active: !target.is_active }),
      )
      toast.success(t("tenants.userUpdatedToast"))
      onUpdated()
    } catch (failure) {
      setError(adminErrorText(failure, t))
    } finally {
      setBusy(false)
    }
  }

  async function handleResetPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!resetUser || busy) return
    if (resetPasswordValue.length < 8) {
      setError(t("password.minLength"))
      return
    }
    setBusy(true)
    setError("")
    try {
      await adminRequest(
        `/platform/users/${resetUser.id}`,
        jsonRequest("PUT", { new_password: resetPasswordValue }),
      )
      toast.success(t("tenants.passwordResetToast"))
      setResetUser(null)
      setResetPasswordValue("")
      onUpdated()
    } catch (failure) {
      setError(adminErrorText(failure, t))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <SheetContent
        className="data-[side=right]:w-full sm:data-[side=right]:max-w-lg"
        showCloseButton={!busy}
      >
        <SheetHeader>
          <SheetTitle>{t("tenants.usersTitle", { name: tenant.name })}</SheetTitle>
          <SheetDescription>{tenant.slug}</SheetDescription>
        </SheetHeader>
        <div className="flex flex-1 flex-col gap-5 overflow-y-auto px-4 pb-6">
          {error && <AdminNotice error>{error}</AdminNotice>}

          <div className="space-y-3">
            {tenant.users.map((account) => (
              <div
                key={account.id}
                className="flex flex-col gap-2 rounded-lg border p-3 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="truncate font-medium">{account.display_name}</span>
                    <Badge variant={account.is_active ? "default" : "secondary"}>
                      {account.is_active ? t("tenants.userActive") : t("tenants.userDisabled")}
                    </Badge>
                  </div>
                  <p className="truncate text-xs text-muted-foreground">{account.email}</p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => {
                      setResetUser(account)
                      setResetPasswordValue("")
                    }}
                  >
                    <KeyRoundIcon />
                    {t("tenants.resetPassword")}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => toggleUserActive(account)}
                  >
                    {account.is_active ? t("tenants.disableUser") : t("tenants.enableUser")}
                  </Button>
                </div>
              </div>
            ))}
          </div>

          {resetUser && (
            <form onSubmit={handleResetPassword} className="space-y-3 rounded-lg border bg-muted/30 p-3">
              <div className="text-sm font-medium">
                {t("tenants.resetPassword")}: {resetUser.email}
              </div>
              <Input
                type="password"
                minLength={8}
                placeholder={t("tenants.newPasswordPrompt")}
                value={resetPasswordValue}
                onChange={(event) => setResetPasswordValue(event.target.value)}
                required
              />
              <div className="flex gap-2">
                <Button type="submit" size="sm" disabled={busy}>
                  {t("common.save")}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() => setResetUser(null)}
                >
                  {t("common.cancel")}
                </Button>
              </div>
            </form>
          )}

          <Separator />

          <form onSubmit={handleAddUser} className="space-y-3">
            <div className="flex items-center gap-2 text-sm font-medium">
              <UserPlusIcon className="size-4" />
              {t("tenants.addUser")}
            </div>
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="add-user-name">{t("tenants.userDisplayName")}</FieldLabel>
                <Input
                  id="add-user-name"
                  maxLength={120}
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="add-user-email">{t("tenants.userEmail")}</FieldLabel>
                <Input
                  id="add-user-email"
                  type="email"
                  maxLength={254}
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="add-user-password">{t("tenants.userPassword")}</FieldLabel>
                <Input
                  id="add-user-password"
                  type="password"
                  minLength={8}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
              </Field>
              <Button type="submit" disabled={busy}>
                <UserPlusIcon />
                {t("tenants.addUser")}
              </Button>
            </FieldGroup>
          </form>
        </div>
      </SheetContent>
    </Sheet>
  )
}

export function TenantManager() {
  const { t } = useLocale()
  const { user } = useAdminSession()
  const isSuperAdmin = user.role === "super_admin"

  const [listing, setListing] = useState<TenantListingState>({ status: "loading" })
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<TenantItem | null>(null)
  const [managingUsersTenantId, setManagingUsersTenantId] = useState<number | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const [statusFilter, setStatusFilter] = useState("all")
  const items = listing.status === "ready" ? listing.items : []
  const filteredItems = items.filter(item => statusFilter === "all" || item.status === statusFilter)
  const statusOptions = [
    { value: "all", label: t("common.all"), count: items.length },
    { value: "active", label: t("tenants.status.active"), count: items.filter(item => item.status === "active").length },
    { value: "suspended", label: t("tenants.status.suspended"), count: items.filter(item => item.status === "suspended").length },
  ]

  const reload = useCallback(() => {
    setRefreshTick((tick) => tick + 1)
  }, [])

  useEffect(() => {
    if (!isSuperAdmin) return
    const controller = new AbortController()
    async function load() {
      try {
        const items = await adminRequest<TenantItem[]>("/platform/tenants", {
          signal: controller.signal,
        })
        if (controller.signal.aborted) return
        setListing({ status: "ready", items })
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

  if (!isSuperAdmin) {
    return (
      <div className="px-4 py-6 lg:px-6">
        <AdminNotice error>{t("tenants.forbidden")}</AdminNotice>
      </div>
    )
  }

  const managingUsersTenant =
    listing.status === "ready" && managingUsersTenantId !== null
      ? listing.items.find((item) => item.id === managingUsersTenantId) ?? null
      : null

  return (
    <div className="flex flex-col gap-6 px-4 py-4 md:py-6 lg:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <StatusFilter value={statusFilter} onValueChange={setStatusFilter} options={statusOptions} label={t("common.status")} />
        <Button onClick={() => setCreating(true)}>
          <PlusIcon />
          {t("tenants.add")}
        </Button>
      </div>

      {listing.status === "loading" && (
        <div className="space-y-2 rounded-lg border p-4">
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
              {t("tenants.retry")}
            </Button>
          </div>
        </div>
      )}

      {listing.status === "ready" && listing.items.length === 0 && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed p-10 text-center">
          <Building2Icon className="size-8 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">{t("tenants.empty")}</p>
        </div>
      )}

      {listing.status === "ready" && listing.items.length > 0 && (
        <div className="overflow-hidden rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("tenants.name")}</TableHead>
                <TableHead>{t("tenants.ownerEmail")}</TableHead>
                <TableHead>{t("tenants.botsQuota")}</TableHead>
                <TableHead>{t("common.status")}</TableHead>
                <TableHead className="text-right">{t("common.actions")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {filteredItems.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5} className="h-24 text-center">
                    {t("common.noResults")}
                  </TableCell>
                </TableRow>
              )}
              {filteredItems.map((tenant) => (
                <TableRow key={tenant.id}>
                  <TableCell>
                    <div className="font-medium">{tenant.name}</div>
                    <div className="text-xs text-muted-foreground">{tenant.slug}</div>
                  </TableCell>
                  <TableCell className="text-sm text-muted-foreground">
                    {tenant.users.length > 0
                      ? tenant.users.map((account) => account.email).join(", ")
                      : "—"}
                  </TableCell>
                  <TableCell className="text-sm tabular-nums">
                    {tenant.bot_count} / {tenant.max_bots}
                  </TableCell>
                  <TableCell>
                    <Badge variant={tenant.status === "active" ? "default" : "secondary"}>
                      {tenant.status === "active"
                        ? t("tenants.status.active")
                        : t("tenants.status.suspended")}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setManagingUsersTenantId(tenant.id)}
                      >
                        <UsersIcon />
                        {t("tenants.manageUsers")}
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => setEditing(tenant)}>
                        <PencilIcon />
                        {t("common.edit")}
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {creating && (
        <CreateTenantSheet
          onClose={() => setCreating(false)}
          onCreated={() => {
            setCreating(false)
            reload()
          }}
        />
      )}

      {editing && (
        <EditTenantSheet
          tenant={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            reload()
          }}
        />
      )}

      {managingUsersTenant && (
        <TenantUsersSheet
          tenant={managingUsersTenant}
          onClose={() => setManagingUsersTenantId(null)}
          onUpdated={reload}
        />
      )}
    </div>
  )
}

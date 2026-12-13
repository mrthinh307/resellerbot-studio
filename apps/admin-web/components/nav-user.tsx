"use client"

import { type FormEvent, useRef, useState } from "react"
import { toast } from "sonner"
import {
  BellIcon,
  CreditCardIcon,
  EllipsisVerticalIcon,
  KeyRoundIcon,
  LogOutIcon,
} from "lucide-react"

import { AdminNotice } from "@/components/admin-notice"
import { useAdminSession } from "@/components/admin-session-provider"
import { useLocale } from "@/components/locale-provider"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"
import { AdminApiError, adminErrorText, adminRequest, jsonRequest } from "@/lib/admin-api"

function getUserPresentation(email: string, displayName?: string) {
  const cleanDisplay = displayName?.trim()
  const localPart = email.split("@", 1)[0].replace(/\+.*$/, "")
  const nameParts = (cleanDisplay || localPart).split(/[\s._-]+/).filter(Boolean)
  const name =
    cleanDisplay ||
    nameParts.map((part) => part[0].toUpperCase() + part.slice(1)).join(" ") ||
    email
  const initials =
    nameParts
      .slice(0, 2)
      .map((part) => Array.from(part)[0])
      .join("")
      .toUpperCase() || "?"
  const hue = Array.from(email.toLowerCase()).reduce(
    (hash, character) => (hash * 31 + character.charCodeAt(0)) % 360,
    0,
  )

  return { name, initials, color: `hsl(${hue} 55% 40%)` }
}

function ChangePasswordDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useLocale()
  const [currentPassword, setCurrentPassword] = useState("")
  const [newPassword, setNewPassword] = useState("")
  const [confirmPassword, setConfirmPassword] = useState("")
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const submitting = useRef(false)

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen && !submitting.current) {
      setCurrentPassword("")
      setNewPassword("")
      setConfirmPassword("")
      setError("")
    }
    onOpenChange(nextOpen)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    if (newPassword.length < 8) {
      setError(t("password.minLength"))
      return
    }
    if (newPassword !== confirmPassword) {
      setError(t("password.mismatch"))
      return
    }

    submitting.current = true
    setSaving(true)
    setError("")
    try {
      await adminRequest(
        "/session/password",
        jsonRequest("PUT", {
          current_password: currentPassword,
          new_password: newPassword,
        }),
      )
      toast.success(t("password.updated"))
      setCurrentPassword("")
      setNewPassword("")
      setConfirmPassword("")
      onOpenChange(false)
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
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("password.change")}</DialogTitle>
          <DialogDescription>{t("password.description")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit}>
          <FieldGroup>
            {error && <AdminNotice error>{error}</AdminNotice>}
            <Field>
              <FieldLabel htmlFor="current-password">{t("password.current")}</FieldLabel>
              <Input
                id="current-password"
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                required
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="new-password">{t("password.new")}</FieldLabel>
              <Input
                id="new-password"
                type="password"
                autoComplete="new-password"
                minLength={8}
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                required
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="confirm-password">{t("password.confirm")}</FieldLabel>
              <Input
                id="confirm-password"
                type="password"
                autoComplete="new-password"
                minLength={8}
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                required
              />
            </Field>
          </FieldGroup>
          <DialogFooter className="mt-6">
            <Button
              type="button"
              variant="outline"
              disabled={saving}
              onClick={() => handleOpenChange(false)}
            >
              {t("common.cancel")}
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? t("common.saving") : t("common.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function NavUser() {
  const { isMobile } = useSidebar()
  const { t } = useLocale()
  const { user } = useAdminSession()
  const [pending, setPending] = useState(false)
  const [passwordOpen, setPasswordOpen] = useState(false)
  const presentation = getUserPresentation(user.email, user.display_name)
  const roleLabel =
    user.role === "super_admin" ? t("role.superAdmin") : t("role.tenantOwner")

  async function signOut() {
    if (pending) return
    setPending(true)
    try {
      await adminRequest("/session", { method: "DELETE" })
      window.location.replace("/login")
    } catch {
      toast.error(t("login.signOutFailed"))
      setPending(false)
    }
  }

  return (
    <>
      <SidebarMenu>
        <SidebarMenuItem>
          <DropdownMenu>
            <DropdownMenuTrigger
              render={<SidebarMenuButton size="lg" className="aria-expanded:bg-muted" />}
            >
              <Avatar className="size-8 rounded-lg">
                <AvatarFallback
                  className="rounded-lg text-white"
                  style={{ backgroundColor: presentation.color }}
                >
                  {presentation.initials}
                </AvatarFallback>
              </Avatar>
              <div className="grid flex-1 text-left text-sm leading-tight">
                <span className="truncate font-medium">{presentation.name}</span>
                <span className="truncate text-xs text-foreground/70">{user.email}</span>
              </div>
              <EllipsisVerticalIcon className="ml-auto size-4" />
            </DropdownMenuTrigger>
            <DropdownMenuContent
              className="min-w-56"
              side={isMobile ? "bottom" : "right"}
              align="end"
              sideOffset={4}
            >
              <DropdownMenuGroup>
                <DropdownMenuLabel className="p-0 font-normal">
                  <div className="flex items-center gap-2 px-1 py-1.5 text-left text-sm">
                    <Avatar className="size-8">
                      <AvatarFallback
                        className="rounded-lg text-white"
                        style={{ backgroundColor: presentation.color }}
                      >
                        {presentation.initials}
                      </AvatarFallback>
                    </Avatar>
                    <div className="grid flex-1 text-left text-sm leading-tight">
                      <span className="truncate font-medium">{presentation.name}</span>
                      <span className="truncate text-xs text-muted-foreground">
                        {roleLabel} · {user.email}
                      </span>
                    </div>
                  </div>
                </DropdownMenuLabel>
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuGroup>
                <DropdownMenuItem onClick={() => setPasswordOpen(true)}>
                  <KeyRoundIcon />
                  {t("password.change")}
                </DropdownMenuItem>
                <DropdownMenuItem disabled>
                  <CreditCardIcon />
                  {t("nav.billing")}
                </DropdownMenuItem>
                <DropdownMenuItem disabled>
                  <BellIcon />
                  {t("nav.notifications")}
                </DropdownMenuItem>
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuItem disabled={pending} onClick={signOut}>
                <LogOutIcon />
                {pending ? t("nav.signingOut") : t("nav.logout")}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </SidebarMenuItem>
      </SidebarMenu>
      <ChangePasswordDialog open={passwordOpen} onOpenChange={setPasswordOpen} />
    </>
  )
}

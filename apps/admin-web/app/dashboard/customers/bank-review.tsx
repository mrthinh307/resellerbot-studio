"use client"

import { useCallback, useMemo, useRef, useState } from "react"
import { RefreshCwIcon, ShieldAlertIcon } from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { TablePagination } from "@/components/table-pagination"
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
  createIdempotencyKey,
  fetchBankEvents,
  formatVndString,
  resolveBankEvent,
  type BankEventItem,
  type BankEventPage,
} from "@/lib/admin-api"
import { localeTag, type MessageKey } from "@/lib/i18n/locale"
import { usePaginatedResource } from "@/lib/use-paginated-resource"
import { cn } from "@/lib/utils"

const STATUS_OPTIONS = [
  { value: "needs_review", labelKey: "bankReview.status.needsReview" },
  { value: "anomaly", labelKey: "bankReview.status.anomaly" },
  { value: "credited", labelKey: "bankReview.status.credited" },
  { value: "rejected", labelKey: "bankReview.status.rejected" },
  { value: "all", labelKey: "bankReview.statusAll" },
] as const

type BankEventQuery = {
  status: string
  reasonCode: string
  pageIndex: number
  pageSize: number
}

function signInAgain() {
  window.location.replace("/login")
}

function eventStatusLabelKey(status: string): MessageKey {
  if (status === "needs_review") return "bankReview.status.needsReview"
  if (status === "anomaly") return "bankReview.status.anomaly"
  if (status === "credited") return "bankReview.status.credited"
  if (status === "rejected") return "bankReview.status.rejected"
  return "orders.status.unknown"
}

function eventStatusVariant(status: string): "default" | "secondary" | "destructive" | "outline" {
  if (status === "credited") return "secondary"
  if (status === "anomaly" || status === "rejected") return "destructive"
  return "outline"
}

function canCreditEvent(event: BankEventItem): boolean {
  if (event.status !== "needs_review") return false
  if (event.reason_code === "account_mismatch") return false
  return true
}

function canResolveEvent(event: BankEventItem): boolean {
  return event.status === "needs_review" || event.status === "anomaly"
}

export function BankReviewTab({
  botId,
  onResolved,
}: {
  botId: number
  onResolved: () => void
}) {
  const { locale, t } = useLocale()
  const [status, setStatus] = useState("needs_review")
  const [reasonCode, setReasonCode] = useState("")
  const [pageIndex, setPageIndex] = useState(0)
  const [pageSize, setPageSize] = useState(20)

  const [resolving, setResolving] = useState<BankEventItem | null>(null)
  const [decision, setDecision] = useState<"credit" | "reject">("reject")
  const [targetUserId, setTargetUserId] = useState("")
  const [reason, setReason] = useState("")
  const [resolveKey, setResolveKey] = useState("")
  const [resolveError, setResolveError] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)

  const query = useMemo<BankEventQuery>(
    () => ({ status, reasonCode: reasonCode.trim(), pageIndex, pageSize }),
    [status, reasonCode, pageIndex, pageSize],
  )

  const buildKey = useCallback(
    (q: BankEventQuery) => `bank-events:${q.status}|${q.reasonCode}|${q.pageIndex}|${q.pageSize}`,
    [],
  )

  const fetcher = useCallback(
    (q: BankEventQuery, signal?: AbortSignal): Promise<BankEventPage> =>
      fetchBankEvents(
        botId,
        {
          status: q.status !== "all" ? q.status : undefined,
          reason_code: q.reasonCode || undefined,
          limit: q.pageSize,
          offset: q.pageIndex * q.pageSize,
        },
        signal,
      ),
    [botId],
  )

  const getTotal = useCallback((p: BankEventPage) => p.total, [])

  const {
    page,
    error,
    isInitialLoading,
    isFetching,
    prefetchPage,
    invalidateAndReload,
  } = usePaginatedResource<BankEventQuery, BankEventPage>({
    scopeKey: botId,
    enabled: true,
    query,
    buildKey,
    fetcher,
    getTotal,
  })

  function openResolve(event: BankEventItem) {
    const creditAllowed = canCreditEvent(event)
    setResolving(event)
    setDecision(creditAllowed ? "credit" : "reject")
    setTargetUserId(event.matched_user_id ?? "")
    setReason("")
    setResolveError("")
    setResolveKey(createIdempotencyKey("bankres"))
  }

  async function submitResolve() {
    if (!resolving || submittingRef.current) return
    setResolveError("")
    const creditAllowed = canCreditEvent(resolving)
    if (decision === "credit" && !creditAllowed) {
      setResolveError(t("bankReview.creditBlocked"))
      return
    }
    const trimmedReason = reason.trim()
    if (!trimmedReason) {
      setResolveError(t("bankReview.reasonRequired"))
      return
    }
    const trimmedUid = targetUserId.trim()
    if (decision === "credit" && !/^\d+$/.test(trimmedUid)) {
      setResolveError(t("bankReview.userIdRequired"))
      return
    }

    submittingRef.current = true
    setSubmitting(true)
    try {
      await resolveBankEvent(botId, resolving.id, {
        decision,
        ...(decision === "credit" ? { telegram_user_id: trimmedUid } : {}),
        reason: trimmedReason,
        idempotency_key: resolveKey || createIdempotencyKey("bankres"),
      })
      toast.success(
        t(decision === "credit" ? "bankReview.creditedToast" : "bankReview.rejectedToast"),
      )
      setResolving(null)
      invalidateAndReload()
      onResolved()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      if (failure instanceof AdminApiError && failure.status === 409) {
        toast.error(adminErrorText(failure, t))
        setResolveError(adminErrorText(failure, t))
        invalidateAndReload()
      } else {
        setResolveError(adminErrorText(failure, t))
      }
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  const statusItems = STATUS_OPTIONS.map((o) => ({ value: o.value, label: t(o.labelKey) }))
  const creditAllowedForActive = resolving ? canCreditEvent(resolving) : false

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Select
            value={status}
            items={statusItems}
            onValueChange={(value) => {
              if (value !== null) {
                setStatus(value)
                setPageIndex(0)
              }
            }}
          >
            <SelectTrigger size="sm" className="w-44" aria-label={t("common.status")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {statusItems.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    {item.label}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>

          <Input
            value={reasonCode}
            onChange={(event) => {
              setReasonCode(event.target.value)
              setPageIndex(0)
            }}
            placeholder={t("bankReview.reasonCodePlaceholder")}
            aria-label={t("bankReview.reasonCode")}
            className="h-8 w-48"
          />
        </div>

        <Button
          variant="outline"
          size="sm"
          disabled={isFetching}
          onClick={() => invalidateAndReload()}
        >
          <RefreshCwIcon className={cn(isFetching && "animate-spin")} aria-hidden="true" />
          {t("common.refresh")}
        </Button>
      </div>

      {isInitialLoading && !error ? (
        <div className="space-y-3 rounded-lg border p-4" role="status" aria-label={t("bankReview.loading")}>
          <Skeleton className="h-6 w-48" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : null}

      {error ? (
        <AdminNotice error>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{adminErrorText(error, t)}</span>
            <Button size="sm" variant="outline" onClick={() => invalidateAndReload()}>
              {t("common.tryAgain")}
            </Button>
          </div>
        </AdminNotice>
      ) : null}

      {page !== null && !error ? (
        <div className={cn("overflow-hidden rounded-lg border transition-opacity", isFetching && "opacity-60")}>
          <Table aria-label={t("bankReview.tableLabel")}>
            <TableHeader>
              <TableRow>
                <TableHead>{t("bankReview.txId")}</TableHead>
                <TableHead className="text-right">{t("bankReview.receivedAmount")}</TableHead>
                <TableHead>{t("bankReview.account")}</TableHead>
                <TableHead>{t("bankReview.detectedCode")}</TableHead>
                <TableHead>{t("common.status")}</TableHead>
                <TableHead>{t("bankReview.reasonCode")}</TableHead>
                <TableHead>{t("bankReview.transferredAt")}</TableHead>
                <TableHead className="text-right">{t("common.actions")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {page.items.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={8} className="h-24 text-center text-muted-foreground">
                    {t("bankReview.empty")}
                  </TableCell>
                </TableRow>
              ) : (
                page.items.map((event) => (
                  <TableRow key={event.id}>
                    <TableCell className="font-mono text-xs">
                      <div>{event.provider_transaction_id}</div>
                      {event.matched_topup_id ? (
                        <div className="text-[11px] text-muted-foreground">
                          {t("bankReview.matchedTopup", { id: event.matched_topup_id })}
                        </div>
                      ) : null}
                    </TableCell>
                    <TableCell className="text-right font-semibold tabular-nums whitespace-nowrap">
                      {formatVndString(event.amount_vnd, locale)}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {event.bank_code} · {event.account_number}
                    </TableCell>
                    <TableCell className="font-mono text-xs">{event.detected_code ?? "—"}</TableCell>
                    <TableCell>
                      <Badge variant={eventStatusVariant(event.status)}>
                        {t(eventStatusLabelKey(event.status))}
                      </Badge>
                    </TableCell>
                    <TableCell className="font-mono text-xs">{event.reason_code}</TableCell>
                    <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                      {new Date(event.transferred_at).toLocaleString(localeTag(locale))}
                    </TableCell>
                    <TableCell className="text-right">
                      {canResolveEvent(event) ? (
                        <Button size="sm" variant="outline" onClick={() => openResolve(event)}>
                          {t("bankReview.resolve")}
                        </Button>
                      ) : (
                        <span className="text-xs text-muted-foreground">
                          {event.resolution_reason || "—"}
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </div>
      ) : null}

      {!error ? (
        <TablePagination
          ariaLabel={t("bankReview.pagination")}
          pageSizeSelectId="bank-events-page-size"
          selectedCount={0}
          total={page ? page.total : null}
          pageIndex={pageIndex}
          pageSize={pageSize}
          pageSizes={[10, 20, 30, 50]}
          disabled={page === null}
          isFetching={isFetching}
          onPageChange={setPageIndex}
          onPageSizeChange={(size) => {
            setPageSize(size)
            setPageIndex(0)
          }}
          onPrefetchPage={prefetchPage}
        />
      ) : null}

      <AlertDialog
        open={resolving !== null}
        onOpenChange={(open) => {
          if (!open && !submittingRef.current) setResolving(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle className="flex items-center gap-2">
              <ShieldAlertIcon className="size-4 text-amber-600 dark:text-amber-400" aria-hidden="true" />
              {t("bankReview.resolveTitle")}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {resolving
                ? t("bankReview.resolveDescription", {
                    amount: formatVndString(resolving.amount_vnd, locale),
                    reason: resolving.reason_code,
                  })
                : ""}
            </AlertDialogDescription>
          </AlertDialogHeader>

          <FieldGroup>
            {resolveError ? <AdminNotice error>{resolveError}</AdminNotice> : null}
            {!creditAllowedForActive ? (
              <AdminNotice>
                {t("bankReview.creditBlocked")}
              </AdminNotice>
            ) : null}

            <Field>
              <FieldLabel htmlFor="bank-resolve-decision">{t("bankReview.decision")}</FieldLabel>
              <Select
                value={decision}
                items={[
                  ...(creditAllowedForActive
                    ? [{ value: "credit", label: t("bankReview.decisionCredit") }]
                    : []),
                  { value: "reject", label: t("bankReview.decisionReject") },
                ]}
                disabled={submitting}
                onValueChange={(value) => {
                  if (value === "credit" || value === "reject") setDecision(value)
                }}
              >
                <SelectTrigger id="bank-resolve-decision" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {creditAllowedForActive ? (
                      <SelectItem value="credit">{t("bankReview.decisionCredit")}</SelectItem>
                    ) : null}
                    <SelectItem value="reject">{t("bankReview.decisionReject")}</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
              <FieldDescription>{t("bankReview.amountReadOnlyHint")}</FieldDescription>
            </Field>

            {decision === "credit" && creditAllowedForActive ? (
              <Field>
                <FieldLabel htmlFor="bank-resolve-user-id">
                  {t("customers.telegramUserId")}
                </FieldLabel>
                <Input
                  id="bank-resolve-user-id"
                  inputMode="numeric"
                  className="font-mono"
                  value={targetUserId}
                  disabled={submitting}
                  onChange={(event) => setTargetUserId(event.target.value)}
                  placeholder={t("bankReview.userIdPlaceholder")}
                />
              </Field>
            ) : null}

            <Field>
              <FieldLabel htmlFor="bank-resolve-reason">{t("orders.reasonLabel")}</FieldLabel>
              <Input
                id="bank-resolve-reason"
                value={reason}
                disabled={submitting}
                maxLength={255}
                onChange={(event) => setReason(event.target.value)}
                placeholder={t("orders.reasonPlaceholder")}
              />
            </Field>
          </FieldGroup>

          <AlertDialogFooter>
            <AlertDialogCancel disabled={submitting}>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              variant={decision === "reject" ? "destructive" : "default"}
              disabled={submitting}
              onClick={() => void submitResolve()}
            >
              {submitting ? t("common.saving") : t("bankReview.confirmResolve")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

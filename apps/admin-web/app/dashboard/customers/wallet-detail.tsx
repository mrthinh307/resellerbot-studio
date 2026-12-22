"use client"

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react"
import { RefreshCwIcon } from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
import { useLocale } from "@/components/locale-provider"
import { TablePagination } from "@/components/table-pagination"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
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
  createIdempotencyKey,
  createWalletAdjustment,
  fetchCustomerWallet,
  fetchWalletTransactions,
  formatVndString,
  parseVndBigInt,
  type CustomerWallet,
  type WalletTransactionPage,
} from "@/lib/admin-api"
import { localeTag } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

function signInAgain() {
  window.location.replace("/login")
}

export function WalletDetailSheet({
  botId,
  userId,
  onClose,
  onAdjusted,
}: {
  botId: number
  userId: string
  onClose: () => void
  onAdjusted: () => void
}) {
  const { locale, t } = useLocale()
  const [wallet, setWallet] = useState<CustomerWallet | null>(null)
  const [txPage, setTxPage] = useState<WalletTransactionPage | null>(null)
  const [txPageIndex, setTxPageIndex] = useState(0)
  const [txPageSize, setTxPageSize] = useState(10)
  const [loading, setLoading] = useState(true)
  const [txLoading, setTxLoading] = useState(false)
  const [error, setError] = useState("")

  // Manual Adjustment draft
  const [deltaInput, setDeltaInput] = useState("")
  const [reason, setReason] = useState("")
  const [adjustError, setAdjustError] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const [idempotencyKey, setIdempotencyKey] = useState(() => createIdempotencyKey("adj"))

  const abortRef = useRef<AbortController | null>(null)
  const txAbortRef = useRef<AbortController | null>(null)
  const submittingRef = useRef(false)

  const loadWalletAndTx = useCallback(async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setLoading(true)
    setError("")
    try {
      const [w, tx] = await Promise.all([
        fetchCustomerWallet(botId, userId, controller.signal),
        fetchWalletTransactions(
          botId,
          userId,
          { limit: txPageSize, offset: txPageIndex * txPageSize },
          controller.signal,
        ),
      ])
      if (controller.signal.aborted) return
      setWallet(w)
      setTxPage(tx)
    } catch (failure) {
      if (controller.signal.aborted) return
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      setError(adminErrorText(failure, t))
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }, [botId, userId, txPageIndex, txPageSize, t])

  const loadTransactionsOnly = useCallback(
    async (pageIdx: number, size: number) => {
      txAbortRef.current?.abort()
      const controller = new AbortController()
      txAbortRef.current = controller
      setTxLoading(true)
      try {
        const tx = await fetchWalletTransactions(
          botId,
          userId,
          { limit: size, offset: pageIdx * size },
          controller.signal,
        )
        if (!controller.signal.aborted) setTxPage(tx)
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) signInAgain()
      } finally {
        if (!controller.signal.aborted) setTxLoading(false)
      }
    },
    [botId, userId],
  )

  useEffect(() => {
    const controller = new AbortController()
    abortRef.current = controller
    async function run() {
      try {
        const [w, tx] = await Promise.all([
          fetchCustomerWallet(botId, userId, controller.signal),
          fetchWalletTransactions(
            botId,
            userId,
            { limit: txPageSize, offset: txPageIndex * txPageSize },
            controller.signal,
          ),
        ])
        if (controller.signal.aborted) return
        setWallet(w)
        setTxPage(tx)
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof AdminApiError && failure.status === 401) {
          signInAgain()
          return
        }
        setError(adminErrorText(failure, t))
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }
    void run()
    return () => {
      controller.abort()
      txAbortRef.current?.abort()
    }
  }, [botId, userId, txPageIndex, txPageSize, t])

  const currentBalance = parseVndBigInt(wallet?.balance_vnd) ?? BigInt(0)
  const parsedDelta = parseVndBigInt(deltaInput)
  const hasValidDelta = parsedDelta !== null && parsedDelta !== BigInt(0)
  const projectedBalance = hasValidDelta ? currentBalance + parsedDelta : null
  const wouldGoNegative = projectedBalance !== null && projectedBalance < BigInt(0)

  async function handleAdjustSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submittingRef.current || !wallet) return
    setAdjustError("")

    if (!hasValidDelta || parsedDelta === null) {
      setAdjustError(t("customers.invalidDelta"))
      return
    }
    if (wouldGoNegative) {
      setAdjustError(t("customers.negativeBalanceBlocked"))
      return
    }
    const trimmedReason = reason.trim()
    if (!trimmedReason) {
      setAdjustError(t("customers.reasonRequired"))
      return
    }

    submittingRef.current = true
    setSubmitting(true)
    try {
      await createWalletAdjustment(botId, userId, {
        delta_vnd: parsedDelta.toString(),
        reason: trimmedReason,
        idempotency_key: idempotencyKey,
      })
      toast.success(t("customers.adjustmentSuccess"))
      setDeltaInput("")
      setReason("")
      setIdempotencyKey(createIdempotencyKey("adj"))
      onAdjusted()
      setTxPageIndex(0)
      void loadWalletAndTx()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      if (failure instanceof AdminApiError && failure.status === 409) {
        setAdjustError(adminErrorText(failure, t))
        void loadWalletAndTx()
      } else {
        setAdjustError(adminErrorText(failure, t))
      }
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => { if (!open && !submittingRef.current) onClose() }}>
      <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-2xl" showCloseButton={!submitting}>
        <SheetHeader>
          <SheetTitle className="font-mono">{t("customers.walletDetailTitle", { id: userId })}</SheetTitle>
          <SheetDescription>{t("customers.walletDetailDescription")}</SheetDescription>
        </SheetHeader>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
          {loading ? (
            <div className="space-y-3">
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-40 w-full" />
              <Skeleton className="h-40 w-full" />
            </div>
          ) : error || !wallet ? (
            <AdminNotice error>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>{error || t("api.notFound")}</span>
                <Button size="sm" variant="outline" onClick={() => void loadWalletAndTx()}>
                  <RefreshCwIcon aria-hidden="true" />
                  {t("common.tryAgain")}
                </Button>
              </div>
            </AdminNotice>
          ) : (
            <div className="flex flex-col gap-5 text-sm">
              <section className="grid grid-cols-1 gap-3 rounded-lg border bg-muted/20 p-4 sm:grid-cols-3">
                <div>
                  <p className="text-xs text-muted-foreground">{t("customers.balance")}</p>
                  <p className="text-lg font-semibold tabular-nums">
                    {formatVndString(wallet.balance_vnd, locale)}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">{t("customers.depositCode")}</p>
                  <p className="font-mono text-sm font-medium">{wallet.deposit_code ?? "—"}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">{t("customers.lastSeq")}</p>
                  <p className="text-sm font-medium tabular-nums">#{wallet.last_entry_seq}</p>
                </div>
              </section>

              <section className="space-y-3 rounded-lg border p-4">
                <div>
                  <h2 className="font-medium">{t("customers.adjustTitle")}</h2>
                  <p className="text-xs text-muted-foreground">{t("customers.adjustDescription")}</p>
                </div>
                <form onSubmit={handleAdjustSubmit} className="space-y-3">
                  {adjustError ? <AdminNotice error>{adjustError}</AdminNotice> : null}
                  <FieldGroup>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <Field>
                        <FieldLabel htmlFor="wallet-delta">{t("customers.deltaVnd")}</FieldLabel>
                        <Input
                          id="wallet-delta"
                          type="text"
                          inputMode="text"
                          className="font-mono"
                          value={deltaInput}
                          disabled={submitting}
                          onChange={(event) => {
                            setDeltaInput(event.target.value)
                            setAdjustError("")
                          }}
                          placeholder={t("customers.deltaPlaceholder")}
                          autoComplete="off"
                        />
                        <FieldDescription>{t("customers.deltaHint")}</FieldDescription>
                      </Field>
                      <Field>
                        <FieldLabel htmlFor="wallet-reason">{t("customers.adjustReason")}</FieldLabel>
                        <Input
                          id="wallet-reason"
                          value={reason}
                          disabled={submitting}
                          maxLength={255}
                          onChange={(event) => {
                            setReason(event.target.value)
                            setAdjustError("")
                          }}
                          placeholder={t("customers.adjustReasonPlaceholder")}
                        />
                      </Field>
                    </div>
                  </FieldGroup>

                  {projectedBalance !== null ? (
                    <div
                      className={cn(
                        "rounded-md border px-3 py-2 text-xs tabular-nums",
                        wouldGoNegative
                          ? "border-destructive/40 bg-destructive/10 text-destructive"
                          : "bg-muted/40 text-foreground",
                      )}
                    >
                      {t("customers.projectedBalance", {
                        current: formatVndString(wallet.balance_vnd, locale),
                        delta: formatVndString(parsedDelta?.toString(), locale, { signed: true }),
                        next: formatVndString(projectedBalance.toString(), locale),
                      })}
                      {wouldGoNegative ? ` · ${t("customers.negativeBalanceBlocked")}` : ""}
                    </div>
                  ) : null}

                  <div className="flex justify-end">
                    <Button
                      type="submit"
                      size="sm"
                      disabled={submitting || !hasValidDelta || wouldGoNegative || !reason.trim()}
                    >
                      {submitting ? t("common.saving") : t("customers.applyAdjustment")}
                    </Button>
                  </div>
                </form>
              </section>

              <Separator />

              <section className="space-y-3">
                <h2 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                  {t("customers.ledgerTitle")}
                </h2>
                <div className={cn("overflow-hidden rounded-lg border transition-opacity", txLoading && "opacity-60")}>
                  <Table aria-label={t("customers.ledgerTitle")}>
                    <TableHeader>
                      <TableRow>
                        <TableHead className="w-14">{t("customers.seq")}</TableHead>
                        <TableHead>{t("customers.kind")}</TableHead>
                        <TableHead className="text-right">{t("customers.delta")}</TableHead>
                        <TableHead className="text-right">{t("customers.balanceAfter")}</TableHead>
                        <TableHead>{t("customers.reason")}</TableHead>
                        <TableHead>{t("customers.time")}</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {!txPage || txPage.items.length === 0 ? (
                        <TableRow>
                          <TableCell colSpan={6} className="h-20 text-center text-xs text-muted-foreground">
                            {t("customers.ledgerEmpty")}
                          </TableCell>
                        </TableRow>
                      ) : (
                        txPage.items.map((tx) => {
                          const delta = parseVndBigInt(tx.delta_vnd)
                          const isPositive = delta !== null && delta > BigInt(0)
                          const isNegative = delta !== null && delta < BigInt(0)
                          return (
                            <TableRow key={tx.id}>
                              <TableCell className="font-mono text-xs text-muted-foreground">
                                #{tx.seq}
                              </TableCell>
                              <TableCell>
                                <Badge variant="outline" className="text-[11px]">
                                  {tx.kind}
                                </Badge>
                              </TableCell>
                              <TableCell
                                className={cn(
                                  "text-right font-medium tabular-nums whitespace-nowrap text-xs",
                                  isPositive && "text-emerald-700 dark:text-emerald-400",
                                  isNegative && "text-destructive",
                                )}
                              >
                                {formatVndString(tx.delta_vnd, locale, { signed: true })}
                              </TableCell>
                              <TableCell className="text-right tabular-nums whitespace-nowrap text-xs">
                                {formatVndString(tx.balance_after_vnd, locale)}
                              </TableCell>
                              <TableCell className="max-w-44 whitespace-normal break-words text-xs">
                                <div>{tx.reason || "—"}</div>
                                <div className="text-[10px] text-muted-foreground">
                                  {tx.ref_type}: {tx.ref_id}
                                </div>
                              </TableCell>
                              <TableCell className="text-[11px] text-muted-foreground whitespace-nowrap">
                                {new Date(tx.created_at).toLocaleString(localeTag(locale))}
                              </TableCell>
                            </TableRow>
                          )
                        })
                      )}
                    </TableBody>
                  </Table>
                </div>
                <TablePagination
                  ariaLabel={t("customers.ledgerPagination")}
                  pageSizeSelectId="wallet-tx-page-size"
                  selectedCount={0}
                  total={txPage ? txPage.total : null}
                  pageIndex={txPageIndex}
                  pageSize={txPageSize}
                  pageSizes={[10, 20, 50]}
                  disabled={txPage === null}
                  isFetching={txLoading}
                  onPageChange={(idx) => {
                    setTxPageIndex(idx)
                    void loadTransactionsOnly(idx, txPageSize)
                  }}
                  onPageSizeChange={(size) => {
                    setTxPageSize(size)
                    setTxPageIndex(0)
                    void loadTransactionsOnly(0, size)
                  }}
                />
              </section>
            </div>
          )}
        </div>

        <SheetFooter className="border-t">
          <Button variant="outline" onClick={() => void loadWalletAndTx()} disabled={loading || submitting}>
            <RefreshCwIcon aria-hidden="true" />
            {t("common.refresh")}
          </Button>
          <Button variant="outline" onClick={onClose} disabled={submitting}>
            {t("common.close")}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}

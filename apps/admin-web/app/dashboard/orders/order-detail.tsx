"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  RefreshCwIcon,
  SendIcon,
  ShieldAlertIcon,
  Undo2Icon,
} from "lucide-react"
import { toast } from "sonner"

import { AdminNotice } from "@/components/admin-notice"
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
import { Textarea } from "@/components/ui/textarea"
import {
  AdminApiError,
  adminErrorText,
  createIdempotencyKey,
  deliverOrderManual,
  fetchOrderDetail,
  formatVndString,
  reconcileOrder,
  refundOrder,
  resendOrderDelivery,
  type OrderDetail,
} from "@/lib/admin-api"
import { localeTag } from "@/lib/i18n/locale"

import { orderStatusBadgeVariant, orderStatusLabelKey } from "./order-manager"

function signInAgain() {
  window.location.replace("/login")
}

export function OrderDetailSheet({
  botId,
  orderId,
  onClose,
  onUpdated,
}: {
  botId: number
  orderId: string
  onClose: () => void
  onUpdated: () => void
}) {
  const { locale, t } = useLocale()
  const [order, setOrder] = useState<OrderDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState("")

  // Action dialogs
  const [deliverOpen, setDeliverOpen] = useState(false)
  const [deliverContent, setDeliverContent] = useState("")
  const [deliverKey, setDeliverKey] = useState("")
  const [deliverError, setDeliverError] = useState("")

  const [refundOpen, setRefundOpen] = useState(false)
  const [refundReason, setRefundReason] = useState("")
  const [refundRecoverCost, setRefundRecoverCost] = useState(false)
  const [refundKey, setRefundKey] = useState("")
  const [refundError, setRefundError] = useState("")

  const [resendOpen, setResendOpen] = useState(false)
  const [resendKey, setResendKey] = useState("")
  const [resendError, setResendError] = useState("")

  const [reconcileOpen, setReconcileOpen] = useState(false)
  const [reconcileResolution, setReconcileResolution] = useState<"complete" | "reject">("complete")
  const [reconcileEvidence, setReconcileEvidence] = useState("")
  const [reconcileContent, setReconcileContent] = useState("")
  const [reconcileCost, setReconcileCost] = useState("")
  const [reconcileReason, setReconcileReason] = useState("")
  const [reconcileRecoverCost, setReconcileRecoverCost] = useState(false)
  const [reconcileKey, setReconcileKey] = useState("")
  const [reconcileError, setReconcileError] = useState("")

  const [acting, setActing] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const actingRef = useRef(false)

  const clearAllSensitive = useCallback(() => {
    setDeliverContent("")
    setReconcileContent("")
  }, [])

  const loadOrder = useCallback(async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setLoading(true)
    setLoadError("")
    try {
      const detail = await fetchOrderDetail(botId, orderId, controller.signal)
      if (controller.signal.aborted) return
      setOrder(detail)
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
  }, [botId, orderId, t])

  useEffect(() => {
    const controller = new AbortController()
    abortRef.current = controller
    async function run() {
      try {
        const detail = await fetchOrderDetail(botId, orderId, controller.signal)
        if (controller.signal.aborted) return
        setOrder(detail)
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
  }, [botId, orderId, t])

  function openDeliver() {
    setDeliverContent("")
    setDeliverError("")
    setDeliverKey(createIdempotencyKey("deliv"))
    setDeliverOpen(true)
  }

  function closeDeliver() {
    setDeliverOpen(false)
    setDeliverContent("")
    setDeliverError("")
  }

  function openRefund() {
    setRefundReason("")
    setRefundRecoverCost(false)
    setRefundError("")
    setRefundKey(createIdempotencyKey("refund"))
    setRefundOpen(true)
  }

  function openResend() {
    setResendError("")
    setResendKey(createIdempotencyKey("resend"))
    setResendOpen(true)
  }

  function openReconcile() {
    setReconcileResolution("complete")
    setReconcileEvidence("")
    setReconcileContent("")
    setReconcileCost("")
    setReconcileReason("")
    setReconcileRecoverCost(false)
    setReconcileError("")
    setReconcileKey(createIdempotencyKey("reconcile"))
    setReconcileOpen(true)
  }

  function closeReconcile() {
    setReconcileOpen(false)
    setReconcileContent("")
    setReconcileError("")
  }

  async function submitDeliver() {
    if (!order || actingRef.current) return
    const content = deliverContent
    if (!content.trim()) {
      setDeliverError(t("orders.deliverContentRequired"))
      return
    }
    actingRef.current = true
    setActing(true)
    setDeliverError("")
    // Clear sensitive plaintext on submit attempt; keep idempotency key for safe retry if network fails
    const key = deliverKey || createIdempotencyKey("deliv")
    try {
      await deliverOrderManual(botId, order.id, {
        content,
        idempotency_key: key,
        expected_version: order.version,
      })
      setDeliverContent("")
      setDeliverOpen(false)
      toast.success(t("orders.deliverSuccess"))
      onUpdated()
      void loadOrder()
    } catch (failure) {
      setDeliverContent("")
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      if (failure instanceof AdminApiError && failure.status === 409) {
        toast.error(t("api.versionConflict"))
        setDeliverError(t("api.versionConflict"))
        void loadOrder()
      } else {
        setDeliverError(adminErrorText(failure, t))
      }
    } finally {
      actingRef.current = false
      setActing(false)
    }
  }

  async function submitRefund() {
    if (!order || actingRef.current) return
    const reason = refundReason.trim()
    if (!reason) {
      setRefundError(t("orders.reasonRequired"))
      return
    }
    actingRef.current = true
    setActing(true)
    setRefundError("")
    const key = refundKey || createIdempotencyKey("refund")
    try {
      await refundOrder(botId, order.id, {
        reason,
        idempotency_key: key,
        expected_version: order.version,
        recover_cost: order.was_completed ? refundRecoverCost : false,
      })
      setRefundOpen(false)
      toast.success(t("orders.refundSuccess"))
      onUpdated()
      void loadOrder()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      if (failure instanceof AdminApiError && failure.status === 409) {
        toast.error(t("api.versionConflict"))
        setRefundError(t("api.versionConflict"))
        void loadOrder()
      } else {
        setRefundError(adminErrorText(failure, t))
      }
    } finally {
      actingRef.current = false
      setActing(false)
    }
  }

  async function submitResend() {
    if (!order || actingRef.current) return
    actingRef.current = true
    setActing(true)
    setResendError("")
    const key = resendKey || createIdempotencyKey("resend")
    try {
      await resendOrderDelivery(botId, order.id, { idempotency_key: key })
      setResendOpen(false)
      toast.success(t("orders.resendSuccess"))
      onUpdated()
      void loadOrder()
    } catch (failure) {
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      setResendError(adminErrorText(failure, t))
    } finally {
      actingRef.current = false
      setActing(false)
    }
  }

  async function submitReconcile() {
    if (!order || actingRef.current) return
    const evidenceCode = reconcileEvidence.trim()
    if (!evidenceCode) {
      setReconcileError(t("orders.evidenceRequired"))
      return
    }
    const costTrimmed = reconcileCost.trim()
    if (costTrimmed && !/^\d+$/.test(costTrimmed)) {
      setReconcileError(t("orders.invalidCost"))
      return
    }
    if (reconcileResolution === "reject" && !reconcileReason.trim()) {
      setReconcileError(t("orders.reasonRequired"))
      return
    }
    actingRef.current = true
    setActing(true)
    setReconcileError("")
    const contentValue = reconcileContent
    const key = reconcileKey || createIdempotencyKey("reconcile")
    try {
      await reconcileOrder(botId, order.id, {
        resolution: reconcileResolution,
        evidence_code: evidenceCode,
        ...(reconcileResolution === "complete" && contentValue.trim()
          ? { content: contentValue }
          : {}),
        ...(costTrimmed ? { actual_cost_vnd: costTrimmed } : {}),
        ...(reconcileReason.trim() ? { reason: reconcileReason.trim() } : {}),
        recover_cost: reconcileRecoverCost,
        idempotency_key: key,
        expected_version: order.version,
      })
      setReconcileContent("")
      setReconcileOpen(false)
      toast.success(t("orders.reconcileSuccess"))
      onUpdated()
      void loadOrder()
    } catch (failure) {
      setReconcileContent("")
      if (failure instanceof AdminApiError && failure.status === 401) {
        signInAgain()
        return
      }
      if (failure instanceof AdminApiError && failure.status === 409) {
        toast.error(t("api.versionConflict"))
        setReconcileError(t("api.versionConflict"))
        void loadOrder()
      } else {
        setReconcileError(adminErrorText(failure, t))
      }
    } finally {
      actingRef.current = false
      setActing(false)
    }
  }

  const allowed = new Set(order?.allowed_actions ?? [])
  const canDeliver = allowed.has("deliver")
  const canRefund = allowed.has("refund")
  const canResend = allowed.has("resend")
  const canReconcile = allowed.has("reconcile")

  const resolutionItems = [
    { value: "complete", label: t("orders.reconcileComplete") },
    { value: "reject", label: t("orders.reconcileReject") },
  ]

  function handleSheetClose(open: boolean) {
    if (!open && !actingRef.current) {
      clearAllSensitive()
      onClose()
    }
  }

  return (
    <>
      <Sheet open onOpenChange={handleSheetClose}>
        <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-xl" showCloseButton={!acting}>
          <SheetHeader>
            <SheetTitle className="flex flex-wrap items-center gap-2 font-mono">
              <span>{order ? order.order_code : t("orders.detailLoading")}</span>
              {order ? (
                <Badge variant={orderStatusBadgeVariant(order.status)} className="font-sans">
                  {t(orderStatusLabelKey(order.status))}
                </Badge>
              ) : null}
            </SheetTitle>
            <SheetDescription>
              {order
                ? `${locale === "vi" ? order.product_name_vi : order.product_name_en} · ${t("orders.qtyValue", { qty: order.quantity })}`
                : t("orders.detailDescription")}
            </SheetDescription>
          </SheetHeader>

          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            {loading ? (
              <div className="space-y-3">
                <Skeleton className="h-24 w-full" />
                <Skeleton className="h-32 w-full" />
                <Skeleton className="h-24 w-full" />
              </div>
            ) : loadError || !order ? (
              <AdminNotice error>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span>{loadError || t("api.notFound")}</span>
                  <Button size="sm" variant="outline" onClick={() => void loadOrder()}>
                    <RefreshCwIcon aria-hidden="true" />
                    {t("common.tryAgain")}
                  </Button>
                </div>
              </AdminNotice>
            ) : (
              <div className="flex flex-col gap-5 text-sm">
                {order.needs_reconciliation ? (
                  <AdminNotice error>
                    <div className="flex items-start gap-2">
                      <AlertTriangleIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                      <span>{t("orders.reconciliationWarning")}</span>
                    </div>
                  </AdminNotice>
                ) : null}

                <section className="space-y-2 rounded-lg border p-3.5">
                  <h2 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                    {t("orders.financials")}
                  </h2>
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                    <div>
                      <dt className="text-muted-foreground">{t("orders.unitPrice")}</dt>
                      <dd className="font-medium tabular-nums">{formatVndString(order.unit_price_vnd, locale)}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.totalAmount")}</dt>
                      <dd className="font-semibold tabular-nums">{formatVndString(order.total_vnd, locale)}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.expectedCost")}</dt>
                      <dd className="tabular-nums">{formatVndString(order.expected_cost_vnd, locale)}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.actualCost")}</dt>
                      <dd className="tabular-nums">{formatVndString(order.actual_cost_vnd, locale)}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.recoveredCost")}</dt>
                      <dd className="tabular-nums">{formatVndString(order.recovered_cost_vnd, locale)}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.profit")}</dt>
                      <dd className="font-semibold tabular-nums">
                        {order.profit_vnd !== null
                          ? formatVndString(order.profit_vnd, locale)
                          : t("orders.missingCost")}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.displayPrice")}</dt>
                      <dd className="tabular-nums">
                        {order.display_amount} {order.display_currency}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.paymentChannel")}</dt>
                      <dd>{order.payment_channel}</dd>
                    </div>
                  </dl>
                </section>

                <section className="space-y-2 rounded-lg border p-3.5">
                  <h2 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                    {t("orders.fulfillmentInfo")}
                  </h2>
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                    <div>
                      <dt className="text-muted-foreground">{t("orders.customer")}</dt>
                      <dd className="font-mono">{order.telegram_user_id}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.source")}</dt>
                      <dd>
                        {t(order.source_origin === "supplier" ? "source.supplierBot" : "source.ownStock")}
                        {order.source_provider ? ` · ${order.source_provider}` : ""}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.fulfillmentMode")}</dt>
                      <dd>{order.fulfillment_mode}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.deliveryStatus")}</dt>
                      <dd>
                        {order.delivery_status} ({order.delivery_parts_sent}/{order.delivery_parts_total})
                      </dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.errorCode")}</dt>
                      <dd className="font-mono">{order.error_code ?? "—"}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">{t("orders.evidenceCode")}</dt>
                      <dd className="font-mono">{order.evidence_code ?? "—"}</dd>
                    </div>
                  </dl>
                </section>

                {order.supplier_purchase ? (
                  <section className="space-y-2 rounded-lg border p-3.5">
                    <h2 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                      {t("orders.supplierPurchaseTitle")}
                    </h2>
                    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                      <div>
                        <dt className="text-muted-foreground">{t("common.status")}</dt>
                        <dd className="font-medium">{order.supplier_purchase.status}</dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("orders.providerType")}</dt>
                        <dd>{order.supplier_purchase.provider_type}</dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("orders.externalOrderCode")}</dt>
                        <dd className="font-mono">{order.supplier_purchase.external_order_code ?? "—"}</dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("orders.attempts")}</dt>
                        <dd className="tabular-nums">{order.supplier_purchase.attempts}</dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("orders.lastError")}</dt>
                        <dd className="font-mono">{order.supplier_purchase.last_error_code ?? "—"}</dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("orders.supplierActualCost")}</dt>
                        <dd className="tabular-nums">
                          {order.supplier_purchase.actual_cost_vnd
                            ? formatVndString(order.supplier_purchase.actual_cost_vnd, locale)
                            : order.supplier_purchase.actual_cost_amount
                              ? `${order.supplier_purchase.actual_cost_amount} ${order.supplier_purchase.actual_cost_currency ?? ""}`
                              : "—"}
                        </dd>
                      </div>
                    </dl>
                  </section>
                ) : null}

                {order.masked_customer_answers &&
                Object.keys(order.masked_customer_answers).length > 0 ? (
                  <section className="space-y-2 rounded-lg border p-3.5">
                    <h2 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                      {t("orders.customerAnswers")}
                    </h2>
                    <dl className="space-y-1.5 text-xs">
                      {Object.entries(order.masked_customer_answers).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-4">
                          <dt className="text-muted-foreground">{k}</dt>
                          <dd className="font-mono text-right break-all">
                            {Array.isArray(v) ? v.join(", ") : String(v ?? "—")}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </section>
                ) : null}

                <section className="space-y-2 rounded-lg border p-3.5">
                  <h2 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                    {t("orders.timeline")}
                  </h2>
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                    <div>
                      <dt className="text-muted-foreground">{t("orders.createdAt")}</dt>
                      <dd>{new Date(order.created_at).toLocaleString(localeTag(locale))}</dd>
                    </div>
                    {order.paid_at ? (
                      <div>
                        <dt className="text-muted-foreground">{t("orders.paidAt")}</dt>
                        <dd>{new Date(order.paid_at).toLocaleString(localeTag(locale))}</dd>
                      </div>
                    ) : null}
                    {order.completed_at ? (
                      <div>
                        <dt className="text-muted-foreground">{t("orders.completedAt")}</dt>
                        <dd>{new Date(order.completed_at).toLocaleString(localeTag(locale))}</dd>
                      </div>
                    ) : null}
                    {order.failed_at ? (
                      <div>
                        <dt className="text-muted-foreground">{t("orders.failedAt")}</dt>
                        <dd>{new Date(order.failed_at).toLocaleString(localeTag(locale))}</dd>
                      </div>
                    ) : null}
                    {order.refunded_at ? (
                      <div>
                        <dt className="text-muted-foreground">{t("orders.refundedAt")}</dt>
                        <dd>{new Date(order.refunded_at).toLocaleString(localeTag(locale))}</dd>
                      </div>
                    ) : null}
                  </dl>
                </section>

                <Separator />

                <section className="space-y-2">
                  <h2 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                    {t("orders.actionsTitle")}
                  </h2>
                  {!canDeliver && !canRefund && !canResend && !canReconcile ? (
                    <p className="text-xs text-muted-foreground">{t("orders.noActionsAvailable")}</p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {canDeliver ? (
                        <Button size="sm" onClick={openDeliver}>
                          <CheckCircle2Icon aria-hidden="true" />
                          {t("orders.actionDeliver")}
                        </Button>
                      ) : null}
                      {canReconcile ? (
                        <Button size="sm" onClick={openReconcile}>
                          <ShieldAlertIcon aria-hidden="true" />
                          {t("orders.actionReconcile")}
                        </Button>
                      ) : null}
                      {canResend ? (
                        <Button size="sm" variant="outline" onClick={openResend}>
                          <SendIcon aria-hidden="true" />
                          {t("orders.actionResend")}
                        </Button>
                      ) : null}
                      {canRefund ? (
                        <Button size="sm" variant="destructive" onClick={openRefund}>
                          <Undo2Icon aria-hidden="true" />
                          {t("orders.actionRefund")}
                        </Button>
                      ) : null}
                    </div>
                  )}
                </section>
              </div>
            )}
          </div>

          <SheetFooter className="border-t">
            <Button variant="outline" onClick={() => void loadOrder()} disabled={loading || acting}>
              <RefreshCwIcon aria-hidden="true" />
              {t("common.refresh")}
            </Button>
            <Button variant="outline" onClick={() => handleSheetClose(false)} disabled={acting}>
              {t("common.close")}
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>

      {/* Manual Delivery Sheet */}
      <Sheet open={deliverOpen} onOpenChange={(open) => { if (!open && !actingRef.current) closeDeliver() }}>
        <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-md" showCloseButton={!acting}>
          <SheetHeader>
            <SheetTitle>{t("orders.deliverTitle")}</SheetTitle>
            <SheetDescription>{t("orders.deliverDescription")}</SheetDescription>
          </SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {deliverError ? <AdminNotice error>{deliverError}</AdminNotice> : null}
              <Field>
                <FieldLabel htmlFor="order-deliver-content">{t("orders.deliverContentLabel")}</FieldLabel>
                <Textarea
                  id="order-deliver-content"
                  rows={8}
                  value={deliverContent}
                  disabled={acting}
                  onChange={(event) => setDeliverContent(event.target.value)}
                  placeholder={t("orders.deliverContentPlaceholder")}
                  className="font-mono text-xs"
                  autoComplete="off"
                />
                <FieldDescription>{t("orders.deliverContentHint")}</FieldDescription>
              </Field>
            </FieldGroup>
          </div>
          <SheetFooter className="border-t">
            <Button onClick={() => void submitDeliver()} disabled={acting}>
              {acting ? t("common.saving") : t("orders.deliverSubmit")}
            </Button>
            <Button variant="outline" onClick={closeDeliver} disabled={acting}>
              {t("common.cancel")}
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>

      {/* Refund AlertDialog */}
      <AlertDialog open={refundOpen} onOpenChange={(open) => { if (!open && !actingRef.current) setRefundOpen(false) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("orders.refundTitle")}</AlertDialogTitle>
            <AlertDialogDescription>
              {order?.was_completed
                ? t("orders.refundCompletedWarning")
                : t("orders.refundDescription")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <FieldGroup>
            {refundError ? <AdminNotice error>{refundError}</AdminNotice> : null}
            <Field>
              <FieldLabel htmlFor="order-refund-reason">{t("orders.reasonLabel")}</FieldLabel>
              <Input
                id="order-refund-reason"
                value={refundReason}
                disabled={acting}
                maxLength={255}
                onChange={(event) => setRefundReason(event.target.value)}
                placeholder={t("orders.reasonPlaceholder")}
              />
            </Field>
            {order?.was_completed ? (
              <label className="flex cursor-pointer items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs">
                <Checkbox
                  checked={refundRecoverCost}
                  disabled={acting}
                  onCheckedChange={(checked) => setRefundRecoverCost(Boolean(checked))}
                />
                <span>{t("orders.recoverCostLabel")}</span>
              </label>
            ) : null}
          </FieldGroup>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={acting}>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={acting} onClick={() => void submitRefund()}>
              {acting ? t("common.saving") : t("orders.actionRefund")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Resend AlertDialog */}
      <AlertDialog open={resendOpen} onOpenChange={(open) => { if (!open && !actingRef.current) setResendOpen(false) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("orders.resendTitle")}</AlertDialogTitle>
            <AlertDialogDescription>{t("orders.resendDescription")}</AlertDialogDescription>
          </AlertDialogHeader>
          {resendError ? <AdminNotice error>{resendError}</AdminNotice> : null}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={acting}>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction disabled={acting} onClick={() => void submitResend()}>
              {acting ? t("common.saving") : t("orders.actionResend")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Reconcile Supplier Sheet */}
      <Sheet open={reconcileOpen} onOpenChange={(open) => { if (!open && !actingRef.current) closeReconcile() }}>
        <SheetContent className="data-[side=right]:w-full sm:data-[side=right]:max-w-md" showCloseButton={!acting}>
          <SheetHeader>
            <SheetTitle>{t("orders.reconcileTitle")}</SheetTitle>
            <SheetDescription>{t("orders.reconcileDescription")}</SheetDescription>
          </SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
            <FieldGroup>
              {reconcileError ? <AdminNotice error>{reconcileError}</AdminNotice> : null}
              <Field>
                <FieldLabel htmlFor="reconcile-resolution">{t("orders.reconcileResolution")}</FieldLabel>
                <Select
                  value={reconcileResolution}
                  items={resolutionItems}
                  disabled={acting}
                  onValueChange={(value) => {
                    if (value === "complete" || value === "reject") setReconcileResolution(value)
                  }}
                >
                  <SelectTrigger id="reconcile-resolution" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {resolutionItems.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
              <Field>
                <FieldLabel htmlFor="reconcile-evidence">{t("orders.evidenceCode")}</FieldLabel>
                <Input
                  id="reconcile-evidence"
                  value={reconcileEvidence}
                  disabled={acting}
                  maxLength={128}
                  onChange={(event) => setReconcileEvidence(event.target.value)}
                  placeholder={t("orders.evidencePlaceholder")}
                />
              </Field>
              {reconcileResolution === "complete" ? (
                <>
                  <Field>
                    <FieldLabel htmlFor="reconcile-content">{t("orders.deliverContentLabel")}</FieldLabel>
                    <Textarea
                      id="reconcile-content"
                      rows={5}
                      value={reconcileContent}
                      disabled={acting}
                      onChange={(event) => setReconcileContent(event.target.value)}
                      placeholder={t("orders.deliverContentPlaceholder")}
                      className="font-mono text-xs"
                      autoComplete="off"
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="reconcile-cost">{t("orders.actualCostVnd")}</FieldLabel>
                    <Input
                      id="reconcile-cost"
                      inputMode="numeric"
                      value={reconcileCost}
                      disabled={acting}
                      onChange={(event) => setReconcileCost(event.target.value)}
                      placeholder={t("orders.actualCostPlaceholder")}
                    />
                  </Field>
                </>
              ) : (
                <>
                  <Field>
                    <FieldLabel htmlFor="reconcile-reason">{t("orders.reasonLabel")}</FieldLabel>
                    <Input
                      id="reconcile-reason"
                      value={reconcileReason}
                      disabled={acting}
                      maxLength={255}
                      onChange={(event) => setReconcileReason(event.target.value)}
                      placeholder={t("orders.reasonPlaceholder")}
                    />
                  </Field>
                  <label className="flex cursor-pointer items-start gap-2 rounded-md border p-3 text-xs">
                    <Checkbox
                      checked={reconcileRecoverCost}
                      disabled={acting}
                      onCheckedChange={(checked) => setReconcileRecoverCost(Boolean(checked))}
                    />
                    <span>{t("orders.recoverCostLabel")}</span>
                  </label>
                </>
              )}
            </FieldGroup>
          </div>
          <SheetFooter className="border-t">
            <Button onClick={() => void submitReconcile()} disabled={acting}>
              {acting ? t("common.saving") : t("orders.reconcileSubmit")}
            </Button>
            <Button variant="outline" onClick={closeReconcile} disabled={acting}>
              {t("common.cancel")}
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>
    </>
  )
}

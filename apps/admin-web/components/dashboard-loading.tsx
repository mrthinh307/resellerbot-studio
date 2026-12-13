"use client"

import { useLocale } from "@/components/locale-provider"
import { Skeleton } from "@/components/ui/skeleton"

function DashboardSkeletonContent() {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        {[0, 1, 2].map((item) => (
          <Skeleton key={item} className="h-48 w-full rounded-xl" />
        ))}
      </div>
      <Skeleton className="min-h-80 flex-1 rounded-xl" />
    </div>
  )
}

export function DashboardLoading() {
  const { t } = useLocale()
  return (
    <div
      className="flex flex-1 flex-col gap-4 px-4 py-4 md:gap-6 md:px-6 md:py-6"
      role="status"
      aria-label={t("dashboard.loading")}
    >
      <DashboardSkeletonContent />
    </div>
  )
}

export function DashboardSessionLoading() {
  const { t } = useLocale()
  return (
    <div className="min-h-svh p-3 md:p-4" role="status" aria-label={t("dashboard.loading")}>
      <div className="flex min-h-[calc(100svh-1.5rem)] w-full overflow-hidden rounded-xl border bg-background md:min-h-[calc(100svh-2rem)]">
        <aside className="hidden w-56 shrink-0 flex-col border-r bg-sidebar p-4 md:flex">
          <div className="flex items-center gap-3">
            <Skeleton className="size-8 rounded-lg" />
            <div className="flex-1 space-y-1.5">
              <Skeleton className="h-3.5 w-24" />
              <Skeleton className="h-3 w-16" />
            </div>
            <Skeleton className="size-4" />
          </div>
          <div className="mt-7 space-y-3">
            <Skeleton className="h-3 w-14" />
            {["w-full", "w-4/5", "w-3/4", "w-5/6", "w-2/3", "w-4/5"].map((width, item) => (
              <Skeleton key={item} className={`h-7 ${width}`} />
            ))}
          </div>
          <div className="mt-auto flex items-center gap-3 border-t pt-4">
            <Skeleton className="size-8 rounded-full" />
            <div className="flex-1 space-y-1.5">
              <Skeleton className="h-3 w-20" />
              <Skeleton className="h-3 w-28" />
            </div>
            <Skeleton className="size-4" />
          </div>
        </aside>
        <main className="flex min-w-0 flex-1 flex-col p-4 md:p-5">
          <div className="mb-4 flex h-7 items-center gap-3">
            <Skeleton className="size-4 rounded-sm" />
            <Skeleton className="h-3.5 w-28" />
            <Skeleton className="h-3.5 w-20" />
          </div>
          <DashboardSkeletonContent />
        </main>
      </div>
    </div>
  )
}

"use client"

import { Skeleton } from "@/components/ui/skeleton"
import { useLocale } from "@/components/locale-provider"

export function CategoriesLoading() {
  const { t } = useLocale()
  return (
    <div className="flex flex-col gap-4 py-4 md:gap-6 md:py-6">
      <div className="flex items-center justify-between gap-2 px-4 lg:px-6">
        <Skeleton className="h-9 w-64" />
        <div className="flex items-center gap-2">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-8 w-24" />
          <Skeleton className="h-8 w-28" />
        </div>
      </div>
      <div className="px-4 lg:px-6">
        <div className="space-y-3 rounded-lg border p-4" role="status" aria-label={t("categories.loading")}>
          <Skeleton className="h-5 w-48" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      </div>
    </div>
  )
}

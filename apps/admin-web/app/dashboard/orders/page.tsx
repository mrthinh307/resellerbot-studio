import type { Metadata } from "next"
import { Suspense } from "react"

import { Skeleton } from "@/components/ui/skeleton"
import { OrderManager } from "./order-manager"

export const metadata: Metadata = { title: "Orders | ResellerBot Studio" }

function OrdersLoading() {
  return (
    <div className="space-y-4 px-4 py-6 lg:px-6">
      <Skeleton className="h-10 w-full rounded-lg" />
      <Skeleton className="h-64 w-full rounded-lg" />
    </div>
  )
}

export default function OrdersPage() {
  return (
    <Suspense fallback={<OrdersLoading />}>
      <OrderManager />
    </Suspense>
  )
}

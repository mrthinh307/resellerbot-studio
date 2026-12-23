import type { Metadata } from "next"
import { Suspense } from "react"

import { Skeleton } from "@/components/ui/skeleton"
import { WalletManager } from "./wallet-manager"

export const metadata: Metadata = { title: "Customers & Wallets | ResellerBot Studio" }

function CustomersLoading() {
  return (
    <div className="space-y-4 px-4 py-6 lg:px-6">
      <Skeleton className="h-10 w-full rounded-lg" />
      <Skeleton className="h-64 w-full rounded-lg" />
    </div>
  )
}

export default function CustomersPage() {
  return (
    <Suspense fallback={<CustomersLoading />}>
      <WalletManager />
    </Suspense>
  )
}

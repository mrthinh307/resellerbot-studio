import type { Metadata } from "next"
import { Suspense } from "react"

import { ProductManager } from "./product-manager"
import { ProductsLoading } from "./products-loading"

export const metadata: Metadata = { title: "Products | TeleBot Studio" }

export default function ProductsPage() {
  return (
    <Suspense fallback={<ProductsLoading />}>
      <ProductManager />
    </Suspense>
  )
}

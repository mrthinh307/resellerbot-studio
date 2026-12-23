import type { Metadata } from "next"
import { Suspense } from "react"

import { CategoryManager } from "./category-manager"
import { CategoriesLoading } from "./categories-loading"

export const metadata: Metadata = { title: "Categories | ResellerBot Studio" }

export default function CategoriesPage() {
  return (
    <Suspense fallback={<CategoriesLoading />}>
      <CategoryManager />
    </Suspense>
  )
}

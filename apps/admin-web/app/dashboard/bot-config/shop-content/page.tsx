import type { Metadata } from "next"

import { ShopContentForm } from "./shop-content-form"

export const metadata: Metadata = {
  title: "Shop & Content | Bot Config | ResellerBot Studio",
}

export default function ShopContentPage() {
  return <ShopContentForm />
}

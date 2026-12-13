import type { Metadata } from "next"

import { ShopContentForm } from "./shop-content-form"

export const metadata: Metadata = {
  title: "Shop & Content | Bot Config | TeleBot Studio",
}

export default function ShopContentPage() {
  return <ShopContentForm />
}

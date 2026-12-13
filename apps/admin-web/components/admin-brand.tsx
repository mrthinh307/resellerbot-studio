"use client"

import Link from "next/link"
import { SendIcon } from "lucide-react"

import { useLocale } from "@/components/locale-provider"

export function AdminBrand() {
  const { t } = useLocale()
  return (
    <Link href="/login" className="flex items-center gap-2 self-center font-medium">
      <div className="flex size-6 items-center justify-center rounded-md bg-primary text-primary-foreground">
        <SendIcon className="size-4" aria-hidden="true" />
      </div>
      <span>{t("brand.store")}</span>
    </Link>
  )
}

import type { Metadata } from "next"

import { AdminBrand } from "@/components/admin-brand"
import { LanguageSwitcher } from "@/components/language-switcher"
import { LoginForm } from "@/components/login-form"

export const metadata: Metadata = { title: "Sign in | ResellerBot Studio" }

export default function LoginPage() {
  return (
    <main className="relative flex min-h-svh flex-col items-center justify-center gap-6 bg-muted p-6 md:p-10">
      <div className="absolute top-4 right-4 md:top-6 md:right-6">
        <LanguageSwitcher />
      </div>
      <div className="flex w-full max-w-sm flex-col gap-6">
        <AdminBrand />
        <LoginForm />
      </div>
    </main>
  )
}

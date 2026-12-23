import type { Metadata } from "next"

import { BankSettingsForm } from "./bank-settings-form"

export const metadata: Metadata = {
  title: "Banking | Bot Config | ResellerBot Studio",
}

export default function BankingPage() {
  return <BankSettingsForm />
}

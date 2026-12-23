import type { Metadata } from "next"

import { SetupChecklist } from "./setup-checklist"

export const metadata: Metadata = {
  title: "Setup Guide | ResellerBot Studio",
}

export default function SetupPage() {
  return <SetupChecklist />
}

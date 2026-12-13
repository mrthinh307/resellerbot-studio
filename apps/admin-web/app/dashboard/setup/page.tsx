import type { Metadata } from "next"

import { SetupChecklist } from "./setup-checklist"

export const metadata: Metadata = {
  title: "Setup Guide | TeleBot Studio",
}

export default function SetupPage() {
  return <SetupChecklist />
}

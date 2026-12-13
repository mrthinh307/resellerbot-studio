import type { Metadata } from "next"

import { TenantManager } from "./tenant-manager"

export const metadata: Metadata = { title: "Tenants | TeleBot Studio" }

export default function TenantsPage() {
  return <TenantManager />
}

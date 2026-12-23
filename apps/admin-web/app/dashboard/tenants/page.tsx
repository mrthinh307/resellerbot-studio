import type { Metadata } from "next"

import { TenantManager } from "./tenant-manager"

export const metadata: Metadata = { title: "Tenants | ResellerBot Studio" }

export default function TenantsPage() {
  return <TenantManager />
}

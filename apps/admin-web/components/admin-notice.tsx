import type { ReactNode } from "react"

export function AdminNotice({ children, error = false }: { children: ReactNode; error?: boolean }) {
  return (
    <div
      role={error ? "alert" : "status"}
      className="rounded-md border bg-muted/40 px-3 py-2 text-sm text-foreground"
    >
      {children}
    </div>
  )
}

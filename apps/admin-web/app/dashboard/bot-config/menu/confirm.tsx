import { useLocale } from "@/components/locale-provider"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"

export type Confirmation = {
  action: string
  title?: string
  summary?: string
  description: string
  destructive?: boolean
  confirm: () => void
}

export function MenuConfirmation({
  value, close,
}: { value: Confirmation | null; close: () => void }) {
  const { t } = useLocale()
  return (
    <AlertDialog open={!!value} onOpenChange={open => { if (!open) close() }}>
      <AlertDialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] overflow-y-auto sm:data-[size=default]:max-w-md">
        <AlertDialogHeader>
          <AlertDialogTitle className="break-words [overflow-wrap:anywhere]">{value?.title ?? value?.action}</AlertDialogTitle>
          <AlertDialogDescription>{value?.description}</AlertDialogDescription>
        </AlertDialogHeader>
        {value?.summary && <p className="rounded-lg bg-muted p-3 text-sm">{value.summary}</p>}
        <AlertDialogFooter>
          <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
          <AlertDialogAction
            data-testid="menu-confirm"
            variant={value?.destructive ? "destructive" : "default"}
            onClick={() => { close(); value?.confirm() }}
          >
            {value?.action}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

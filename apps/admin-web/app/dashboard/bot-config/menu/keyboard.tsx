import { useState, type ReactNode } from "react"
import { DndContext, closestCenter, useDraggable, useDroppable, type DragEndEvent } from "@dnd-kit/core"
import { toast } from "sonner"
import { AlertCircle, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Copy, Ellipsis, Eye, EyeOff, GripVertical, Plus, Trash2 } from "lucide-react"

import { useLocale } from "@/components/locale-provider"
import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"

import { ButtonSheet } from "./button-sheet"
import { MenuConfirmation, type Confirmation } from "./confirm"
import { actionName, issueText, type Issue, type MenuButton, type MenuConfig, type MenuKind, type MenuRows } from "./menu"

type Position = { row: number; column: number }
type Editing = Position & { button: MenuButton; copy?: boolean }

function newId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), n => n.toString(16).padStart(2, "0")).join("")
}

function DropTarget({ row, column, children, cell = false }: Position & { children: ReactNode; cell?: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: `cell:${row}:${column}`, data: { row, column } })
  return (
    <div ref={setNodeRef} className={cn("min-w-0 rounded-lg", cell && "@container/cell", isOver && "ring-2 ring-ring")}>
      {children}
    </div>
  )
}

function ButtonCell({ button, row, column, edit, problem, kind, children }: Editing & {
  edit: () => void
  problem?: string
  kind: MenuKind
  children: ReactNode
}) {
  const { t, locale } = useLocale()
  const { setNodeRef, setActivatorNodeRef, attributes, listeners, transform, isDragging } =
    useDraggable({ id: button.id, data: { row, column } })
  const label = button.label[locale] || button.label.vi || button.label.en || t("menu.edit")
  return (
    <DropTarget row={row} column={column} cell>
      <div
        ref={setNodeRef}
        style={transform ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)` } : undefined}
        className={cn(
          "relative grid h-full min-w-0 grid-cols-2 items-center gap-x-1 rounded-xl border bg-background p-1.5 transition-colors hover:border-foreground/35 @min-[13rem]/cell:flex",
          isDragging && "z-10 shadow-md", problem && "border-destructive",
          !button.visible && "border-dashed bg-muted/50",
        )}
      >
        <Button size="icon-sm" variant="ghost" className="size-9 cursor-grab touch-none text-muted-foreground active:cursor-grabbing pointer-coarse:size-11"
          ref={setActivatorNodeRef} {...attributes} {...listeners}
          aria-label={`${t("common.dragToReorder")} · ${label}`}
        >
          <GripVertical />
        </Button>
        <button
          data-testid="menu-button"
          id={`${kind}-${row}-${column}`}
          aria-describedby={problem ? "issue-" + button.id : undefined}
          className="col-span-2 row-start-2 grid min-h-11 min-w-0 flex-1 cursor-pointer content-center gap-1 rounded-md px-1 py-1 text-left focus-visible:outline-ring hover:underline"
          onClick={edit}
          title={label}
          aria-label={`${label} · ${t("menu.position", {row: row + 1, column: column + 1})}`}
        >
          <span className={cn("break-words font-medium [overflow-wrap:anywhere]", !button.visible && "line-through")}>{label}</span>
          <span className="truncate text-xs text-muted-foreground">
            {button.visible ? actionName(t, button.action.type) : t("common.hidden")}
          </span>
          {problem && <span className="flex items-center gap-1 text-xs text-destructive" id={"issue-" + button.id}>
            <AlertCircle className="size-3 shrink-0" />{problem}
          </span>}
        </button>
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button size="icon" className="justify-self-end pointer-coarse:size-11" variant="ghost" aria-label={`${t("common.actions")} · ${label}`} />}>
            <Ellipsis />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">{children}</DropdownMenuContent>
        </DropdownMenu>
      </div>
    </DropTarget>
  )
}

export function KeyboardEditor({ botId, kind, config, actions, update, issues }: {
  botId: number
  kind: MenuKind
  config: MenuConfig
  actions: string[]
  update: (next: MenuConfig) => void
  issues: Issue[]
}) {
  const { t } = useLocale()
  const [editing, setEditing] = useState<Editing | null>(null)
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null)
  const menu = config[kind]
  const { rows } = menu
  const count = rows.flat().length
  const full = count >= 30
  function setRows(next: MenuRows) {
    const enabled = menu.enabled || (count === 0 && next.some(row => row.length))
    update({ ...config, [kind]: { ...menu, enabled, rows: next } })
  }
  function splice(row: number, column: number, remove: number, ...items: MenuButton[]) {
    const next = rows.map(list => list.slice())
    next[row].splice(column, remove, ...items)
    setRows(next)
  }
  function move(from: Position, to: Position) {
    if (!rows[to.row]) return
    const next = rows.map(list => list.slice())
    if (from.row !== to.row && rows[to.row].length === 4) {
      toast.error(t("menu.fullRow"))
      return
    }
    const [item] = next[from.row].splice(from.column, 1)
    next[to.row].splice(to.column, 0, item)
    setRows(next)
  }
  function drop({ active, over }: DragEndEvent) {
    if (active.data.current && over?.data.current) {
      move(active.data.current as Position, over.data.current as Position)
    }
  }
  function removeRow(row: number) {
    const confirm = () => setRows(rows.filter((_, index) => index !== row))
    if (!rows[row].length) return confirm()
    setConfirmation({
      action: t("menu.rowDelete", {row: row + 1}), description: t("menu.removeHint"), destructive: true, confirm,
    })
  }
  function duplicate(row: number, column: number, button: MenuButton) {
    setEditing({ row, column, copy: true, button: { ...button, id: newId() } })
  }
  function add(row: number) {
    setEditing({ row, column: rows[row]?.length ?? 0, button: {
      id: newId(), visible: true, label: { vi: "", en: "" }, action: { type: actions[0] },
    } })
  }
  function applyButton(button: MenuButton) {
    if (!editing) return
    const { row, column, copy } = editing
    if (!rows[row]) {
      setRows([[button]])
    } else if (copy && rows[row].length === 4) {
      const next = rows.filter(list => list.length)
      next.splice(next.indexOf(rows[row]) + 1, 0, [button])
      setRows(next)
    } else {
      splice(row, column + (copy ? 1 : 0), copy ? 0 : 1, button)
    }
    setEditing(null)
  }

  return (
    <div className="grid min-w-0 gap-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold tracking-tight">{t(`menu.${kind}`)}</h2>
        <label className="flex min-h-11 shrink-0 cursor-pointer items-center gap-2 text-sm font-medium">
          {t(menu.enabled ? "menu.enabled" : "menu.disabled")}
          <Switch id={kind} aria-label={t(`menu.${kind}`)} checked={menu.enabled}
            onCheckedChange={enabled => update({ ...config, [kind]: { ...menu, enabled } })}
          />
        </label>
      </div>
      <p className="-mt-3 max-w-prose leading-relaxed text-muted-foreground">{t(kind === "quick_menu" ? "menu.quickHint" : "menu.inlineHint")}</p>
      {kind === "inline_menu" && (
        <label className="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-lg bg-muted/50 px-3 py-2">
          {t("menu.after")}
          <Switch checked={config.inline_menu.show_after_welcome} disabled={!menu.enabled}
            onCheckedChange={show_after_welcome => update({
              ...config, inline_menu: { ...config.inline_menu, show_after_welcome },
            })}
          />
        </label>
      )}
      {!menu.enabled && count > 0 && <p role="status" className="rounded-lg bg-muted p-3 text-sm">{t("menu.hiddenMenu")}</p>}
      {!rows.length && (
        <div className="grid justify-items-center gap-3 rounded-xl border border-dashed bg-muted/30 px-4 py-9 text-center">
          <p className="max-w-sm text-sm leading-relaxed text-muted-foreground">{t("menu.firstHelp")}</p>
          <Button data-testid="menu-first-button" size="lg" className="pointer-coarse:h-11" disabled={!actions.length} onClick={() => add(0)}>
            <Plus />{t("menu.firstButton")}
          </Button>
        </div>
      )}
      <DndContext onDragEnd={drop} collisionDetection={closestCenter}>
        {rows.map((buttons, row) => (
          <section className="grid min-w-0 gap-2.5 border-t pt-3" key={row}>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="mr-auto flex items-baseline gap-2 font-semibold">{t("menu.row", { row: row + 1 })}
                <span className="text-xs font-normal text-muted-foreground">{t("menu.rowCount", { count: buttons.length })}</span>
              </h3>
              {buttons.length < 4 && (
                <DropTarget row={row} column={buttons.length}>
                  <Button data-testid="menu-add-button" variant="outline" size="sm"
                    disabled={full || !actions.length}
                    className="h-9 pointer-coarse:h-11"
                    aria-label={t("menu.rowAdd", {row: row + 1})}
                    onClick={() => add(row)}
                  >
                    <Plus />{t("menu.add")}
                  </Button>
                </DropTarget>
              )}
              <Button size="icon" className="text-muted-foreground hover:text-destructive pointer-coarse:size-11" variant="ghost" aria-label={t("menu.rowDelete", {row: row + 1})} onClick={() => removeRow(row)}>
                <Trash2 />
              </Button>
            </div>
            {!buttons.length && <p className="rounded-lg border border-dashed p-3 text-center text-xs text-muted-foreground">{t("menu.dropHere")}</p>}
            <div className="grid min-w-0 grid-cols-[repeat(auto-fit,minmax(min(100%,9.5rem),1fr))] @lg/main:grid-cols-[repeat(auto-fit,minmax(min(100%,13rem),1fr))] gap-2">
              {buttons.map((button, column) => {
                const position = { row, column }
                const issue = issues.find(item => item.path.startsWith(`${kind}.rows.${row}.${column}.`))
                return (
                  <ButtonCell
                    key={button.id} {...position} button={button}
                    kind={kind}
                    problem={issue ? issueText(t, issue) : !actions.includes(button.action.type) ? t("menu.issue.unavailable_action") : undefined}
                    edit={() => setEditing({ ...position, button })}
                  >
                    <DropdownMenuItem onClick={() => setEditing({ ...position, button })}>
                      {t("common.edit")}
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => splice(row, column, 1, { ...button, visible: !button.visible })}>
                      {button.visible ? <EyeOff /> : <Eye />}{t(button.visible ? "common.hide" : "common.show")}
                    </DropdownMenuItem>
                    <DropdownMenuItem disabled={full} onClick={() => duplicate(row, column, button)}>
                      <Copy />{t("menu.duplicate")}
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem disabled={!column} onClick={() => move(position, { row, column: column - 1 })}>
                      <ArrowLeft />{t("menu.left")}
                    </DropdownMenuItem>
                    <DropdownMenuItem disabled={column === buttons.length - 1} onClick={() => move(position, { row, column: column + 1 })}>
                      <ArrowRight />{t("menu.right")}
                    </DropdownMenuItem>
                    <DropdownMenuItem disabled={!row || rows[row - 1].length >= 4} onClick={() => move(position, { row: row - 1, column })}>
                      <ArrowUp />{t("menu.up")}
                    </DropdownMenuItem>
                    <DropdownMenuItem disabled={row === rows.length - 1 || rows[row + 1].length >= 4} onClick={() => move(position, { row: row + 1, column })}>
                      <ArrowDown />{t("menu.down")}
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem variant="destructive" onClick={() => setConfirmation({
                      action: t("common.delete"), description: t("menu.removeButton"),
                      destructive: true, confirm: () => splice(row, column, 1),
                    })}>
                      <Trash2 />{t("common.delete")}
                    </DropdownMenuItem>
                  </ButtonCell>
                )
              })}
            </div>
          </section>
        ))}
      </DndContext>
      {rows.length > 0 && <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-4">
        <Button data-testid="menu-add-row" variant="outline" disabled={rows.length >= 30}
          onClick={() => setRows([...rows, []])}>
          <Plus />{t("menu.addRow")}
        </Button>
        <span className="text-xs text-muted-foreground tabular-nums">{t("menu.limit", { count })}</span>
        <p className="w-full text-xs leading-5 text-muted-foreground">{t("menu.dragHint")}</p>
      </div>}
      {editing && (
        <ButtonSheet botId={botId} initial={editing.button} actions={actions}
          adding={editing.column === (rows[editing.row]?.length ?? 0)}
          copying={!!editing.copy} others={rows.flat().filter(item => item.id !== editing.button.id)}
          position={t("menu.position", {row: editing.row + 1, column: editing.column + 1})}
          quick={kind === "quick_menu"}
          close={() => setEditing(null)}
          apply={applyButton}
        />
      )}
      <MenuConfirmation value={confirmation} close={() => setConfirmation(null)} />
    </div>
  )
}

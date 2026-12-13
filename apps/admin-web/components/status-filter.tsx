"use client"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

export function StatusFilter({ value, onValueChange, options, label }: {
  value: string
  onValueChange: (value: string) => void
  options: { value: string; label: string; count: number }[]
  label: string
}) {
  return (
    <>
      <Select value={value} onValueChange={next => { if (next !== null) onValueChange(next) }} items={options}>
        <SelectTrigger size="sm" className="w-fit @4xl/main:hidden" aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectGroup>
            {options.map(option => <SelectItem key={option.value} value={option.value}>{option.label} ({option.count})</SelectItem>)}
          </SelectGroup>
        </SelectContent>
      </Select>
      <div role="group" aria-label={label} className="hidden h-9 w-fit items-center gap-0.5 rounded-lg bg-muted p-[3px] @4xl/main:flex">
        {options.map(option => (
          <Button key={option.value} variant="ghost" size="sm" aria-pressed={value === option.value}
            onClick={() => onValueChange(option.value)}
            className="h-full gap-1.5 rounded-md px-2 text-foreground/60 aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm dark:aria-pressed:bg-input/30">
            {option.label}
            {option.value !== "all" && <Badge variant="secondary" className="h-5 min-w-5 rounded-full bg-muted-foreground/30 px-1 tabular-nums">{option.count}</Badge>}
          </Button>
        ))}
      </div>
    </>
  )
}

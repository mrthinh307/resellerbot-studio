"use client"

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useLocale } from "@/components/locale-provider"

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useLocale()

  return (
    <Select
      value={locale}
      items={[
        { value: "vi", label: t("language.vietnamese") },
        { value: "en", label: t("language.english") },
      ]}
      onValueChange={(value) => {
        if (value === "vi" || value === "en") setLocale(value)
      }}
    >
      <SelectTrigger aria-label={t("language.switch")} className="w-30" size="sm">
        <SelectValue placeholder={t("language.label")} />
      </SelectTrigger>
      <SelectContent align="end">
        <SelectItem value="vi">{t("language.vietnamese")}</SelectItem>
        <SelectItem value="en">{t("language.english")}</SelectItem>
      </SelectContent>
    </Select>
  )
}

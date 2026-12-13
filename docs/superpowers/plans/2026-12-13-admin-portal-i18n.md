# Admin Portal Localization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Localize the complete Admin Portal in Vietnamese by default, with English as a persistent user-selectable language.

**Architecture:** Add typed `vi` and `en` message dictionaries and a client locale provider initialized from a validated `admin_locale` cookie. Nest the existing CurrencyProvider under the locale provider so it continues to format with the active language and currency. Keep all route paths, API contracts, catalog values, and saved Bot Config data language-neutral, while translating visible copy through one shared `t` function.

**Tech Stack:** Next.js 16 App Router with Cache Components, React context, TypeScript, existing shadcn/ui `Select`, browser cookies, and `Intl` formatters. Do not add an i18n dependency.

**Spec:** `docs/superpowers/specs/2026-12-13-admin-portal-i18n-design.md`

## Global Constraints

- Vietnamese is the default when no valid language preference is stored.
- The owner can switch between Vietnamese and English from the sign-in page and the existing authenticated Settings dialog.
- The selected language is remembered in a non-sensitive `admin_locale` cookie with path `/`, `SameSite=Lax`, a one-year lifetime, and `Secure` on HTTPS.
- The existing `admin_currency` cookie and VND/USD preference remain unchanged.
- Do not add locale prefixes to URLs or change backend responses and schemas.
- Do not translate product, category, shop, supplier, or Telegram customer content stored by the owner.
- Keep existing URLs, filter query parameters, authentication, catalog data, and Bot Config localStorage values unchanged.
- Keep request-time cookie reads behind a Suspense boundary because Cache Components are enabled.

## Review Focus

- Missing, malformed, or unsupported cookie values must select Vietnamese. Verify with no cookie and an invalid cookie in the locale foundation task.
- A language switch must preserve the active route and query parameters and survive a reload. Verify on login, Dashboard, Bots, Categories, Products, Tenants, and Bot Config in the shell and final verification tasks.
- Interpolated counts, currency, dates, accessibility labels, loading and empty states, and error messages must change with the selected locale. Verify representative examples in each screen task.
- Switching interface language must not rewrite locally stored Bot Config fields or the existing Vietnamese and English Telegram completion templates. Verify before and after switching in the Bot Config task.
- Sign-in and authenticated pages must expose the selected language through `document.documentElement.lang`. Verify both values while switching from either entry point.

---

### Task 1: Locale runtime and shared navigation

**Files:**
- Create: `apps/admin-web/lib/i18n/locale.ts`
- Create: `apps/admin-web/lib/i18n/messages.vi.ts`
- Create: `apps/admin-web/lib/i18n/messages.en.ts`
- Create: `apps/admin-web/components/locale-provider.tsx`
- Create: `apps/admin-web/components/request-locale-provider.tsx`
- Create: `apps/admin-web/components/language-switcher.tsx`
- Create: `apps/admin-web/components/session-check-fallback.tsx`
- Modify: `apps/admin-web/app/layout.tsx`
- Modify: `apps/admin-web/app/dashboard/layout.tsx`
- Modify: `apps/admin-web/components/site-header.tsx`
- Modify: `apps/admin-web/components/login-form.tsx`
- Modify: `apps/admin-web/components/admin-brand.tsx`
- Modify: `apps/admin-web/components/app-sidebar.tsx`
- Modify: `apps/admin-web/components/nav-main.tsx`
- Modify: `apps/admin-web/components/nav-documents.tsx`
- Modify: `apps/admin-web/components/nav-secondary.tsx`
- Modify: `apps/admin-web/components/nav-user.tsx`
- Modify: `apps/admin-web/components/ui/breadcrumb.tsx`
- Modify: `apps/admin-web/components/ui/sheet.tsx`
- Modify: `apps/admin-web/components/ui/sidebar.tsx`
- Preserve and connect the existing `SettingsDialog` language selector through `LocaleProvider`.
- Modify: `apps/admin-web/lib/admin-navigation.ts`

**Interfaces:**
- `Locale` is the union `"vi" | "en"`.
- `resolveLocale(value: string | undefined): Locale` validates the cookie and defaults to `"vi"`.
- `translate(locale: Locale, key: MessageKey, values?: Record<string, string | number>): string` returns a localized message with named interpolation.
- `useLocale(): { locale: Locale; setLocale(locale: Locale): void; t: Translator }` is the client interface for visible text.
- `RequestLocaleProvider` reads `admin_locale` and `admin_currency` with Next.js `cookies()`, then nests `LocaleProvider` and the existing `CurrencyProvider` within Suspense.

- [ ] **Step 1: Define the locale type, cookie name, and fallback behavior** in `lib/i18n/locale.ts`. Use only `"vi"` and `"en"`, with `"vi"` as the fallback.
- [ ] **Step 2: Create matching Vietnamese and English dictionaries** for shared navigation, sign-in, language controls, theme controls, and common actions. Type the English dictionary against the Vietnamese key set and make interpolation keys explicit in the translator API.
- [ ] **Step 3: Implement `LocaleProvider` and `RequestLocaleProvider`** so the provider receives the locale read on the server, updates the context and `document.documentElement.lang` immediately, and stores the preference in `admin_locale` with path `/`, `SameSite=Lax`, `Max-Age=31536000`, and `Secure` only when the page uses HTTPS.
- [ ] **Step 4: Place the request locale reader behind Suspense in the root layout** and keep the static fallback in Vietnamese. Preserve the existing theme and tooltip providers.
- [ ] **Step 5: Reuse the language toggle in the existing Settings dialog** for authenticated pages and add the shared shadcn/ui language switcher to the sign-in screen. Show `Tiếng Việt` and `English` as the choices.
- [ ] **Step 6: Translate the shared shell and login screen** using the provider, including sidebar navigation, account menu, sign-in errors, accessibility labels, loading fallbacks, localized route labels, and browser page titles.
- [ ] **Step 7: Verify the shell manually** with no cookie, an invalid cookie, both switch directions, reload, and navigation. Confirm the current URL and query string remain unchanged and `document.documentElement.lang` matches the selected language.

### Task 2: Dashboard and shared formatters

**Files:**
- Modify: `apps/admin-web/lib/i18n/messages.vi.ts`
- Modify: `apps/admin-web/lib/i18n/messages.en.ts`
- Modify: `apps/admin-web/lib/admin-api.ts`
- Modify: `apps/admin-web/lib/dashboard-preview.ts`
- Modify: `apps/admin-web/components/section-cards.tsx`
- Modify: `apps/admin-web/components/chart-area-interactive.tsx`
- Modify: `apps/admin-web/components/data-table.tsx`
- Modify: `apps/admin-web/app/dashboard/page.tsx`

**Interfaces:**
- `adminErrorText(error: unknown, t: Translator): string` returns localized frontend API errors while preserving the existing status mapping.
- `money(value: number, locale: Locale, currency: Currency): string` formats values using the selected locale and existing currency preference.
- `formatVnd(amount: number, locale: Locale): string` formats VND in product and preview surfaces using the selected locale.
- Dashboard source and date-range state use stable language-neutral keys. Display labels come from `t`.

- [ ] **Step 1: Add Dashboard, source, chart, order-table, and API-error messages** to both dictionaries. Include labels, button names, empty states, tooltip text, date ranges, and pagination accessibility names.
- [ ] **Step 2: Localize `adminErrorText`** by accepting the translator and retain the existing `422`, `409`, `404`, `403`, and fallback meanings.
- [ ] **Step 3: Make source and date-range values language-neutral** in the Dashboard preview and render their names through the translator. Keep the filtering behavior unchanged.
- [ ] **Step 4: Localize Dashboard cards, chart, order detail drawer, money, date labels, and source filters** using the shared locale and currency contexts. Keep VND/USD selection behavior unchanged.
- [ ] **Step 5: Verify the Dashboard manually** in both locales and both currency modes. Check daily and monthly totals, tooltips, filters, order details, formatting, and the empty-table message.

### Task 3: Categories and Products

**Files:**
- Modify: `apps/admin-web/lib/i18n/messages.vi.ts`
- Modify: `apps/admin-web/lib/i18n/messages.en.ts`
- Modify: `apps/admin-web/app/dashboard/categories/page.tsx`
- Create: `apps/admin-web/app/dashboard/categories/categories-loading.tsx`
- Modify: `apps/admin-web/app/dashboard/categories/category-manager.tsx`
- Modify: `apps/admin-web/app/dashboard/categories/category-table.tsx`
- Modify: `apps/admin-web/app/dashboard/categories/category-form.tsx`
- Modify: `apps/admin-web/app/dashboard/products/page.tsx`
- Create: `apps/admin-web/app/dashboard/products/products-loading.tsx`
- Modify: `apps/admin-web/app/dashboard/products/product-manager.tsx`
- Modify: `apps/admin-web/app/dashboard/products/product-table.tsx`
- Modify: `apps/admin-web/app/dashboard/products/product-form.tsx`
- Modify: `apps/admin-web/components/telegram-emoji-picker.tsx`

**Interfaces:**
- Category and product status values, query parameters, column visibility state, and action types remain language-neutral.
- Form and manager components obtain display text through `useLocale().t` and pass localized strings to shared notices and API error formatting.

- [ ] **Step 1: Add all category and product messages** for filters, counts, columns, search, loading, empty and retry states, pagination, forms, validation, dialogs, bulk actions, success/error toasts, and accessibility labels.
- [ ] **Step 2: Translate Category screens** while retaining URL query synchronization, selection behavior, reorder behavior, inline edits, and all API payloads.
- [ ] **Step 3: Translate Product screens** while retaining category filters, URL query synchronization, selection behavior, reorder behavior, inline edits, and all API payloads.
- [ ] **Step 4: Translate the shared emoji picker labels and accessible names** and load matching localized labels and search terms without changing stored recent emoji values or selection behavior.
- [ ] **Step 5: Verify Categories and Products manually** in both locales. Check each status tab, counts, search, category filtering, column menu, page-size controls, empty/loading/error states, forms, validation, dialog actions, and toasts.

### Task 4: Bot Config

**Files:**
- Modify: `apps/admin-web/lib/i18n/messages.vi.ts`
- Modify: `apps/admin-web/lib/i18n/messages.en.ts`
- Modify: `apps/admin-web/app/dashboard/bot-config/page.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/layout.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/bot-config-header.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/bot-config-store.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/bot-source/page.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/bot-source/bot-source-form.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/bot-source/connect-source-sheet.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/shop-content/page.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/shop-content/shop-content-form.tsx`

**Interfaces:**
- Bot Config display labels use the shared locale translator.
- `BotConfigState`, its localStorage schema, bilingual completion templates, and owner-entered content remain unchanged.

- [ ] **Step 1: Add Bot Config messages** for navigation, source setup, shop content, field help, validation, file upload, confirmation dialogs, reset flows, and local preview notifications.
- [ ] **Step 2: Translate Bot Config pages and forms** without changing `STORAGE_KEY`, state shape, persisted field values, or the `vi` and `en` completion template fields. Format VND and sync times with the active locale.
- [ ] **Step 3: Verify Bot Config manually** by changing language before and after editing preview data. Confirm the UI changes language while locally saved fields and completion templates remain byte-for-byte equivalent.

### Task 5: Documentation and final verification

**Files:**
- Modify: `apps/admin-web/README.md`
- Modify: `apps/admin-web/lib/i18n/messages.vi.ts`
- Modify: `apps/admin-web/lib/i18n/messages.en.ts`
- Review all files changed in Tasks 1–4.

- [ ] **Step 1: Document the default language and preference behavior** in the Admin Web README.
- [ ] **Step 2: Audit translation parity** by comparing all dictionary keys and checking for remaining owner-facing English literals outside technical identifiers and owner-authored data.
- [ ] **Step 3: Run `npm run lint`** from `apps/admin-web/` and resolve any failures.
- [ ] **Step 4: Run `npm run build`** from `apps/admin-web/` and resolve any failures while preserving any existing Next dev server.
- [ ] **Step 5: Complete a manual browser walkthrough** of sign-in, Dashboard, Bots, Categories, Products, Tenants, and Bot Config in both languages. Verify bot switching and Super Admin visibility, the locale cookie persists after reload and across navigation, the existing currency preference still works, and query parameters and saved data remain intact.

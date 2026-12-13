# Admin Portal Localization Design

## Intent

Make the private Admin Portal usable in Vietnamese by default while allowing its owner to switch the interface to English. Remember the choice in a browser cookie across sign-in, page navigation, and reloads.

## Goals

- Vietnamese is the default when no valid language preference is stored.
- The owner can switch between Vietnamese and English from the sign-in page and the existing Settings dialog in the authenticated sidebar.
- Labels, instructions, empty/loading/error states, confirmation dialogs, toasts, accessibility names, and page headings follow the selected language.
- Dates and monetary values use the selected locale's formatting while honoring the existing VND/USD preference.
- The selected language is exposed through the document's `lang` attribute.
- Existing URLs, filter query parameters, authentication, catalog data, and bot configuration persistence continue to work.

## Non-goals

- Do not translate product, category, shop, or supplier content stored by the owner. Those values remain user data and already have their own Vietnamese/English fields where applicable.
- Do not translate Telegram customer messages or change the bilingual completion templates in Bot Config.
- Do not alter the existing VND/USD currency preference or its cookie.
- Do not add locale prefixes to URLs or change backend responses and schemas.
- Do not change the visual layout beyond adding the language switcher.

## Current context

- The Next.js App Router root layout currently sets `html lang` to English and wraps the app in the theme and tooltip providers.
- The authenticated dashboard layout reads the owner session cookie inside a Suspense boundary.
- Dashboard, Categories, Products, Bot Config, login, navigation, and shared controls contain English UI text.
- The current workspace also contains Bots and Tenants screens plus a bot switcher. Their labels already use shared locale keys and the tenant link remains restricted to Super Admins.
- `adminErrorText` maps API status codes to English messages.
- Bot Config stores owner-entered values in localStorage. Its editable Telegram completion templates already contain separate `vi` and `en` values.
- The application enables Next.js Cache Components, so request-time cookie reads must stay behind an appropriate Suspense boundary.
- The authenticated sidebar already opens a Settings dialog with language, theme, and currency controls. CurrencyProvider persists the separate VND/USD preference.

## Approaches

1. **Shared typed message dictionaries with a locale provider and preference cookie.** Keeps current URLs and fits the two-locale private portal. The provider supplies translated text to existing screens, and shared messages make translation completeness auditable. This is the selected approach.
2. **Locale-prefixed routing with `next-intl`.** Provides standard locale routing and room for more languages, but requires moving current routes and updating links, auth redirects, query-state handling, and tests. That routing complexity does not help this private two-language portal enough to justify the change.
3. **Inline language conditionals in each component.** Avoids shared infrastructure but duplicates branching and makes missing translations and inconsistent wording harder to find. It is not selected.

## Design

- Define the locale as the stable union `"vi" | "en"` and keep it separate from translated display strings.
- Store the preference in a non-sensitive `admin_locale` cookie with path `/`, `SameSite=Lax`, a one-year lifetime, and `Secure` on HTTPS. Ignore invalid cookie values and fall back to Vietnamese.
- Read the cookie in a request-time locale boundary under Suspense. Pass its validated value to a client locale provider so the initial translated UI is rendered in the stored language. Update the provider state, cookie, and `document.documentElement.lang` immediately when the owner switches languages.
- Keep translations in centrally typed Vietnamese and English message dictionaries. Use one translation hook with simple named interpolation for counts, product names, and other dynamic values. Require English messages to satisfy the Vietnamese message-key type.
- Reuse the existing Settings dialog for the authenticated language selector and keep a language selector on the sign-in page. Do not add a duplicate selector to the header.
- Keep route paths, status keys, source keys, form values, and saved Bot Config data language-neutral. Translate only their visible labels.
- Format dates using `Intl` with the active locale. Preserve the existing VND/USD preference and format monetary values through CurrencyProvider.
- Translate client-visible API errors from the existing status code mapping rather than changing the backend contract.
- Localize browser page titles from the same route labels where they are currently shown.

## Affected areas

- Root locale provider, message dictionaries, cookie parsing, and language selector.
- Root locale and currency providers, authenticated header and sidebar navigation, the existing Settings dialog, and sign-in form.
- Dashboard cards, revenue chart, order table, and shared status text.
- Bots, Tenants, bot switching, and role-based navigation.
- Category and product managers, tables, forms, pagination, filters, dialogs, validation messages, and loading fallbacks.
- Bot Config overview, source connection, shop content forms, local preview notifications, and labels. Owner-authored values and templates remain untouched.
- Frontend API error text and Admin Web setup documentation.

## Acceptance criteria

- A new browser without an `admin_locale` cookie opens in Vietnamese and without an `admin_currency` cookie uses the existing VND default.
- Selecting English updates the current screen and `html lang`, survives a reload and navigation, and remains selected at sign-in.
- Selecting Vietnamese has the same immediate and persistent behavior.
- Every owner-facing UI message in the scoped pages is available in both dictionaries, including dynamic messages and accessibility text.
- Existing query parameters, authentication, Bot Config localStorage values, catalog data, currency preference, and API payloads remain unchanged.
- `npm run lint` and `npm run build` pass.
- Manual browser verification covers both locales on login, Dashboard, Bots, Categories, Products, Tenants, Bot Config, bot switching, representative dialogs, empty/loading/error states, and persisted preference after reload.

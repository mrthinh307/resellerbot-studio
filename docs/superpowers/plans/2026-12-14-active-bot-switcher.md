# Active Bot Search Implementation Plan

**Goal:** Original bot dropdown plus search; preserve header placement.
**Spec:** ../specs/2026-12-14-active-bot-switcher-design.md

- [x] Restore original trigger, list rows and switch behavior in bot-switcher.tsx.
- [x] Add localized search with Base UI filter provider/input/list and manual name/username/slug matching.
- [x] Remove translations used only by the superseded redesign.
- [x] Adapt browser coverage and inspect desktop/mobile screenshots.
- [x] Run lint, build and browser verification.

Existing unrelated edits remain untouched. No backend changes.

Verification: lint and build passed. E2E_SWITCHER_ONLY=1 passed with no browser console, page or HTTP errors. Desktop/mobile screenshots inspected. Full bot-config suite encountered an HTTP 500 on /dashboard/bot-config/bot-source RSC navigation; not resolved as part of this UI-only change.

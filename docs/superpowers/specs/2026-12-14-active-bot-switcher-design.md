# Active bot search

Final user direction: restore the original dropdown UI and its original position below the sidebar logo. Add only a search field.

Keep the original trigger, compact bot rows, status dots, selected checkmark, Manage bots action and toast behavior. Filter by bot name, username or slug without case sensitivity. Show localized no-match text and reset the query when closing. Use Base UI menu filtering primitives for keyboard navigation and search focus. Keep English/Vietnamese translations and mobile viewport constraints.

Earlier footer and redesigned popover approaches were superseded by this direction.

Verification: frontend lint/build, browser search (including spaces and uppercase), keyboard selection, persisted active bot, query reset, original row height, collapsed sidebar, mobile and Vietnamese.

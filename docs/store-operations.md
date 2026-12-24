# Store Operations Runbook

Operational guide for running per-bot wallets, SePay bank top-ups, inventory, orders, and supplier fulfillment in Milestone 5.

## Payment model & scope decisions

- **VND Wallet (SePay) buys all configured products** across `supplier`, `inventory`, and `manual` fulfillment modes. Telegram Stars (`XTR`) checkout is **skipped** by product decision (D1).
- **Ledger math**: 64-bit integer VND ledger (`bot_wallets` / `wallet_transactions`). USD display values are rounded half-up once on the order total and never render `$0.00` for positive VND amounts.
- **`internal_source_v1` purchases**: catalog sync is enabled, but automated purchase remains **disabled** pending a verified upstream API contract. Only `canboso_v2` supports automated purchase.
- **Reseller API (`/api`)**: deferred to Milestone 6 (currently placeholder).

## 1. SePay webhook setup & security

Each bot has **at most one** unique `(environment, normalized_account)` mapping (`bot_bank_settings`). Account numbers are stored as text so leading zeros are preserved.

1. Open **Admin Portal → Bot Config → Banking**.
2. Choose **Environment**:
   - `test` for staging/sandbox verification.
   - `live` for production customer transfers.
   - Never reuse the same account number across two bots in the same environment (`409 bank_account_in_use`).
3. Enter **Bank code** (e.g. `VCB`, `MB`, `ACB`), **Account number / VA**, and **Beneficiary account name**.
4. Enter a write-only **Webhook Secret** (encrypted at rest with `Fernet` using `APP_ENCRYPTION_KEY`; never returned by the API or stored in browser storage).
5. Register the bot's read-only webhook URL in SePay:
   ```text
   POST <TELEGRAM_WEBHOOK_BASE_URL>/webhooks/bank/sepay/{bot_id}
   ```
   *(If `TELEGRAM_WEBHOOK_BASE_URL` is unset, the API cannot display the full webhook URL.)*

### Signature & request requirements

- Required headers:
  - `X-SePay-Timestamp`: Unix epoch seconds (must be within **±300 seconds** of server UTC time).
  - `X-SePay-Signature`: lowercase hex HMAC-SHA256 digest (`sha256=` prefix optional) computed over `<timestamp>.<raw_request_body>` using the bot's `webhook_secret`.
- Max payload size: **256 KB** (`413 payload_too_large`).
- Requests with invalid/expired signatures return `401 invalid_signature` and **never** insert review rows.
- Outgoing transfers (`transferType: "out"`) are acknowledged and ignored.

### Secret rotation

1. Update the secret in **Bot Config → Banking** and confirm the warning dialog.
2. Immediately update the matching secret in SePay. While out of sync, SePay webhooks fail with `401` and must be replayed from SePay after rotation finishes.

## 2. Top-up codes (`NP...`) & review queue

- Customer top-up codes follow `NP<8-char-wallet-code><8-char-suffix>` (18 chars total, Crockford-like alphabet excluding `0/1/I/O`) and expire after **30 minutes**.
- Duplicate webhooks with matching `provider_transaction_id` and payload hash are idempotent (credited **once**).
- Unmatched transfers land in **Admin Portal → Customers & Wallets → Unmatched Bank Events**:
  - `needs_review` (`amount_mismatch`, `missing_code`, `ambiguous_code`, `code_not_found`, `topup_expired`, `topup_already_paid`, `environment_mismatch`, `bot_not_active`): inspect bank statement, then **Resolve → Credit** (exact received VND amount is read-only) or **Reject** with a required reason.
  - `anomaly` (`payload_hash_mismatch`) and `account_mismatch`: **cannot** be manually credited. Reject after confirming with the bank/SePay and investigate potential tampering.
- Customer wallet deposits **never** count as store revenue or profit.

## 3. Product `fulfillment_mode` & inventory

- `unconfigured`: legacy self-stocked products and detached supplier products backfill here during migration `0012`. Customers **cannot** check out `unconfigured` items. Edit each product in **Products** and choose `inventory` or `manual`.
- `inventory`: self-stocked digital keys/accounts encrypted at rest (`Fernet`) with HMAC deduplication.
  - Import via **Admin Portal → Inventory → Import batch**.
  - Limits: **500 non-empty lines**, **4 KB per line**, **2 MB per batch**. Duplicates and blank lines are skipped. Plaintext is cleared immediately on submit/close and never redisplayed.
  - Fulfillment transitions reserved items to `sold` and records exact batch `unit_cost_vnd`.
- `manual`: wallet is debited immediately and the order stays `pending` until an operator delivers it via **Orders → Order Detail → Deliver manually** (or `/admin` in Telegram). Delivery content is capped at **32 KB** and cleared from the UI after submit. Define an internal response SLA (e.g., 15–30 minutes during support hours) and keep `owner_order_alerts` enabled with a valid `owner_telegram_id`.
- `supplier`: fixed for active supplier-synced products (cannot be switched manually). Currently automated purchase works for `canboso_v2`.

## 4. Unknown supplier outcomes & refunds

### Unknown outcomes (`needs_reconciliation = true`)

When a supplier purchase times out, returns `5xx`, or returns an ambiguous response:

- The order stays in `processing` with `needs_reconciliation = true`.
- **Never** blindly refund the customer or retry with a **new** idempotency key — doing so risks double-charging the upstream balance.
- Check the supplier portal/order history using the `supplier_purchase` metadata (`external_order_code` / `attempts` / `last_error_code`).
- Resolve explicitly via **Orders → Order Detail → Reconcile supplier**:
  - **Confirm fulfilled (Complete)**: enter the verified `evidence_code`, delivered content, and actual cost (`actual_cost_vnd`).
  - **Confirm failed (Reject / Refund)**: enter `evidence_code`, reason, and optional `recover_cost` flag.

### Refunds & cost accounting

- **Pre-delivery refund** (`was_completed = false`): credits the full order total back to the customer wallet and releases reserved (unsold) inventory back to `available`. Does **not** affect gross revenue or profit.
- **Post-delivery refund** (`was_completed = true`): credits the full order total back to the customer wallet. Delivered credentials **cannot** be revoked, and **`sold` inventory items are NEVER returned to stock**.
  - Revenue is reduced by the order total on the `refunded_at` date (`Asia/Ho_Chi_Minh`).
  - Check **Supplier cost was recovered (`recovered_cost`)** only if the supplier actually refunded/credited the cost; otherwise gross profit absorbs the unrecovered cost.

## 5. Health monitoring

Check the **Dashboard Overview** (`GET /api/admin/bots/{bot_id}/overview`) `health` indicators regularly:

| Indicator | Healthy value | Action if non-zero / true |
| --- | --- | --- |
| `ledger_discrepancy_count` | `0` | Pause bot immediately and audit `wallet_transactions` vs `bot_wallets.balance_vnd`. |
| `paid_unsettled_orders_count` | `0` | Check worker process and `orders` in `pending`/`processing`. |
| `needs_reconciliation_orders_count` | `0` | Open **Orders** with *Needs reconciliation* filter and resolve via supplier portal evidence. |
| `expired_lease_jobs_count` | `0` | Verify `StoreJobWorker` is running; expired leases reclaim automatically on next cycle. |
| `needs_attention_jobs_count` | `0` | Inspect failing jobs (e.g., `telegram_forbidden`, missing delivery content) and resend or notify customer. |
| `expired_reservations_count` | `0` | Investigate stuck inventory reservations older than checkout/order TTL. |
| `pending_bank_reviews_count` | `0` | Clear queue in **Customers & Wallets → Unmatched Bank Events**. |
| `missing_owner_alert_target` | `false` | Set numeric `owner_telegram_id` in **Bot Config → Bot & Source**. |

## 6. Pause, rollback & backups

- **Pause safely**: To stop new purchases/top-ups during an incident, disable bank receiving in **Bot Config → Banking** and set the bot status to `paused` in **My Bots**. In-flight jobs and webhooks already accepted remain durable in the database.
- **Never downgrade or wipe a live ledger**: Do **not** run `alembic downgrade` or truncate `wallet_transactions`, `orders`, `bank_events`, or `inventory_items` on production databases. Fix forward with a new migration or compensating ledger adjustment.
- **Encryption key & DB backups**:
  - Store `APP_ENCRYPTION_KEY` in the deployment's secret store and supply it through an environment variable. Back up the key for data recovery. Losing or rotating it without re-encryption renders all stored `BOT_TOKEN`s, supplier API keys, SePay webhook secrets, inventory items, and encrypted order deliveries unreadable.
  - Enable scheduled PostgreSQL point-in-time recovery (PITR) or encrypted daily dumps; verify restore on a disposable database periodically.

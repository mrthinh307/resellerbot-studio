import assert from "node:assert/strict"
import { execFileSync, spawn } from "node:child_process"
import crypto from "node:crypto"
import fs from "node:fs"
import net from "node:net"
import os from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright-core"

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const WEB_ROOT = path.resolve(__dirname, "..")
const REPO_ROOT = path.resolve(WEB_ROOT, "..", "..")
const PYTHON_EXE = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
const NEXT_BIN = path.join(WEB_ROOT, "node_modules", "next", "dist", "bin", "next")

const TEST_EMAIL = "owner@e2e.test"
const TEST_PASSWORD = "e2e-owner-password"
const DIST_DIR = ".next-e2e-commerce"

const CANARY_SEPAY_SECRET = "e2e_sepay_whsec_CANARY_998877"
const CANARY_INV_KEY_1 = "e2e-inv-key-ALPHA-CANARY:pass1"
const CANARY_INV_KEY_2 = "e2e-inv-key-BETA-CANARY:pass2"
const CANARY_MANUAL_SECRET = "e2e-manual-secret-CANARY-4455"

function findChromeExecutable() {
  const candidates = [
    process.env.CHROME_PATH,
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  ].filter(Boolean)
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) return candidate
  }
  throw new Error("Could not find Chrome or Edge executable for E2E tests.")
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer()
    server.unref()
    server.on("error", reject)
    server.listen(0, "127.0.0.1", () => {
      const address = server.address()
      const port = typeof address === "object" && address ? address.port : 0
      server.close((err) => (err ? reject(err) : resolve(port)))
    })
  })
}

async function waitForHttp(url, expectedStatus, timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, { redirect: "manual" })
      if (expectedStatus.includes(response.status)) return
    } catch {
      // Retry until deadline
    }
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  throw new Error(`Timed out waiting for ${url}`)
}

function killProcessTree(child) {
  if (!child || child.pid === undefined) return
  if (process.platform === "win32") {
    try {
      execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" })
      return
    } catch {
      // Fallback
    }
  }
  try {
    child.kill("SIGKILL")
  } catch {
    // Ignore
  }
}

function seedCommerceDatabase(dbUrl, fernetKey) {
  const script = `
import asyncio
import json
from datetime import UTC, datetime, timedelta
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.models import (
    BankEvent,
    BotInstance,
    BotSetting,
    CatalogCategory,
    CatalogProduct,
    Order,
    SupplierSource,
    UserPreference,
)
from resellerbot_studio.db.wallets import get_or_create_wallet, post_entry
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope

async def main():
    db_url = ${JSON.stringify(dbUrl)}
    cipher = SecretCipher(${JSON.stringify(fernetKey)})
    now = datetime.now(UTC)
    async with database_engine(make_url(db_url)) as engine:
        sessions = async_sessionmaker(engine)
        async with sessions.begin() as session:
            bot1 = await session.get(BotInstance, 1)
            bot1.status = "active"
            bot1.owner_telegram_id = 9999
            bot1.enabled_modules = ["store"]

            bot1_setting = await session.get(BotSetting, 1)
            if bot1_setting is None:
                bot1_setting = BotSetting(
                    bot_id=1,
                    shop_name="Flagship E2E",
                    owner_order_alerts=True,
                )
                session.add(bot1_setting)
            else:
                bot1_setting.shop_name = "Flagship E2E"
                bot1_setting.owner_order_alerts = True

            bot2 = BotInstance(
                tenant_id=1,
                name="Zero Orders Bot",
                slug="zero-orders-bot",
                status="active",
                owner_telegram_id=9999,
                enabled_modules=["store"],
            )
            session.add(bot2)
            await session.flush()

            cat = CatalogCategory(
                bot_id=1, name_vi="Danh mục E2E", name_en="E2E Category", is_visible=True
            )
            session.add(cat)
            await session.flush()

            sup_source = SupplierSource(
                bot_id=1,
                name="Canboso E2E",
                provider_type="canboso_v2",
                api_url="https://canboso.example.test",
                api_key_encrypted=cipher.encrypt("tgb_e2e_seed_key_hidden"),
                status="connected",
            )
            session.add(sup_source)
            await session.flush()

            prod_legacy = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="SP Cũ Chưa Cấu Hình",
                name_en="Legacy Unconfigured",
                price_vnd=50_000,
                fulfillment_mode="unconfigured",
                is_visible=True,
            )
            prod_inv = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Key Kho Pro",
                name_en="Inventory Key Pro",
                price_vnd=100_000,
                unit_cost_vnd=40_000,
                fulfillment_mode="inventory",
                is_visible=True,
            )
            prod_manual = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Dịch Vụ Thủ Công",
                name_en="Manual Service VIP",
                price_vnd=60_000,
                unit_cost_vnd=20_000,
                fulfillment_mode="manual",
                is_visible=True,
            )
            prod_sup = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                source_id=sup_source.id,
                external_product_id="ext-gmail-1",
                external_product_type="account",
                name_vi="Gmail Nguồn E2E",
                name_en="Supplier Gmail E2E",
                price_vnd=60_000,
                source_price_vnd=20_000,
                stock_quantity=10,
                fulfillment_mode="supplier",
                is_visible=True,
            )
            session.add_all([prod_legacy, prod_inv, prod_manual, prod_sup])
            await session.flush()

            # Customer preference & wallet (+500k deposit excluded from revenue/profit)
            session.add(UserPreference(bot_id=1, telegram_user_id=5001, language="en"))
            scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="system", actor_id="seed")
            await get_or_create_wallet(session, scope1, 5001)
            await post_entry(
                session,
                scope1,
                5001,
                kind="deposit",
                delta_vnd=500_000,
                idempotency_key="seed-dep-500k",
                ref_type="topup",
                ref_id="seed-t1",
                actor_kind="webhook",
                actor_id="sepay",
                reason="Initial topup",
            )

            # Task 14 worked-example orders in current VN day:
            # ORD-A (own, completed): 100k revenue, 70k cost -> 30k profit
            # ORD-B (supplier, completed): 60k revenue, 20k cost -> 40k profit
            # ORD-PRE (own, pre-delivery refunded): excluded from revenue & profit
            # Total: Net Revenue = 160,000 VND, Gross Profit = 70,000 VND
            ord_a = Order(
                bot_id=1,
                order_code="ORD-A",
                confirmation_id="conf-ord-a",
                telegram_user_id=5001,
                product_id_snapshot=prod_inv.id,
                product_name_vi="Key Kho Pro",
                product_name_en="Inventory Key Pro",
                fulfillment_mode="inventory",
                source_origin="own",
                quantity=1,
                unit_price_vnd=100_000,
                total_vnd=100_000,
                expected_cost_vnd=70_000,
                actual_cost_vnd=70_000,
                recovered_cost_vnd=0,
                profit_vnd=30_000,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="100,000 VND",
                locale="en",
                status="completed",
                delivery_status="sent",
                delivery_encrypted=cipher.encrypt(json.dumps({"items": ["seed-key-1"]})),
                was_completed=True,
                created_at=now - timedelta(minutes=30),
                paid_at=now - timedelta(minutes=30),
                completed_at=now - timedelta(minutes=29),
            )
            ord_b = Order(
                bot_id=1,
                order_code="ORD-B",
                confirmation_id="conf-ord-b",
                telegram_user_id=5001,
                product_id_snapshot=prod_sup.id,
                product_name_vi="Gmail Nguồn E2E",
                product_name_en="Supplier Gmail E2E",
                fulfillment_mode="supplier",
                source_origin="supplier",
                source_provider="canboso_v2",
                quantity=1,
                unit_price_vnd=60_000,
                total_vnd=60_000,
                expected_cost_vnd=20_000,
                actual_cost_vnd=20_000,
                recovered_cost_vnd=0,
                profit_vnd=40_000,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="60,000 VND",
                locale="en",
                status="completed",
                delivery_status="sent",
                delivery_encrypted=cipher.encrypt(json.dumps({"items": ["sup-delivered-1"]})),
                answers_encrypted=cipher.encrypt(json.dumps({"email": "alice@example.test"})),
                was_completed=True,
                created_at=now - timedelta(minutes=20),
                paid_at=now - timedelta(minutes=20),
                completed_at=now - timedelta(minutes=19),
            )
            ord_pre = Order(
                bot_id=1,
                order_code="ORD-PRE",
                confirmation_id="conf-ord-pre",
                telegram_user_id=5001,
                product_id_snapshot=prod_inv.id,
                product_name_vi="Key Kho Pro",
                product_name_en="Inventory Key Pro",
                fulfillment_mode="inventory",
                source_origin="own",
                quantity=1,
                unit_price_vnd=250_000,
                total_vnd=250_000,
                expected_cost_vnd=None,
                actual_cost_vnd=None,
                recovered_cost_vnd=0,
                profit_vnd=None,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="250,000 VND",
                locale="en",
                status="refunded",
                was_completed=False,
                created_at=now - timedelta(minutes=15),
                paid_at=now - timedelta(minutes=15),
                refunded_at=now - timedelta(minutes=14),
            )
            # Pending manual order (excluded from revenue/profit until delivered)
            ord_man = Order(
                bot_id=1,
                order_code="ORD-MAN",
                confirmation_id="conf-ord-man",
                telegram_user_id=5001,
                product_id_snapshot=prod_manual.id,
                product_name_vi="Dịch Vụ Thủ Công",
                product_name_en="Manual Service VIP",
                fulfillment_mode="manual",
                source_origin="own",
                quantity=1,
                unit_price_vnd=60_000,
                total_vnd=60_000,
                expected_cost_vnd=20_000,
                actual_cost_vnd=None,
                recovered_cost_vnd=0,
                profit_vnd=None,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="60,000 VND",
                locale="en",
                status="pending",
                was_completed=False,
                created_at=now - timedelta(minutes=10),
                paid_at=now - timedelta(minutes=10),
            )
            session.add_all([ord_a, ord_b, ord_pre, ord_man])

            # Unmatched SePay bank event for review queue
            bank_ev = BankEvent(
                bot_id=1,
                provider="sepay",
                environment="test",
                provider_transaction_id="SEPAY-E2E-REV-1",
                payload_hash="e" * 64,
                amount_vnd=120_000,
                account_number="001234567890",
                bank_code="VCB",
                detected_code="NPABCD2345EFGH6789",
                transferred_at=now - timedelta(minutes=5),
                status="needs_review",
                reason_code="amount_mismatch",
            )
            session.add(bank_ev)
        print("SEED_OK")

asyncio.run(main())
`
  const out = execFileSync(PYTHON_EXE, ["-X", "utf8", "-c", script], {
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      PYTHONPATH: path.join(REPO_ROOT, "apps", "platform-backend"),
    },
    encoding: "utf8",
  })
  assert(out.includes("SEED_OK"), `Unexpected seed output: ${out}`)
}

async function main() {
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "resellerbot-e2e-commerce-"))
  const dbPath = path.join(tempDir, "e2e.db").replace(/\\/g, "/")
  const dbUrl = `sqlite+aiosqlite:///${dbPath}`
  const fernetKey =
    process.env.APP_ENCRYPTION_KEY ||
    crypto.randomBytes(32).toString("base64").replace(/\+/g, "-").replace(/\//g, "_")
  const apiPort = await getFreePort()
  const webPort = await getFreePort()
  const apiOrigin = `http://127.0.0.1:${apiPort}`
  const webOrigin = `http://127.0.0.1:${webPort}`

  const passwordHash = execFileSync(
    PYTHON_EXE,
    [
      "-X",
      "utf8",
      "-c",
      `from resellerbot_studio.admin_api.auth import hash_password; print(hash_password("${TEST_PASSWORD}"))`,
    ],
    { cwd: REPO_ROOT, encoding: "utf8" },
  ).trim()

  let apiProcess = null
  let webProcess = null
  let browser = null

  try {
    apiProcess = spawn(
      PYTHON_EXE,
      [
        "-X",
        "utf8",
        "-m",
        "uvicorn",
        "tests.e2e_app_factory:create_e2e_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        String(apiPort),
        "--no-access-log",
      ],
      {
        cwd: REPO_ROOT,
        env: {
          ...process.env,
          PYTHONPATH: path.join(REPO_ROOT, "apps", "platform-backend"),
          DATABASE_URL: dbUrl,
          OWNER_TELEGRAM_ID: "9999",
          ADMIN_EMAIL: TEST_EMAIL,
          ADMIN_PASSWORD_HASH: passwordHash,
          ADMIN_WEB_ORIGIN: webOrigin,
          APP_ENCRYPTION_KEY: fernetKey,
          TELEGRAM_WEBHOOK_BASE_URL: "https://hooks.e2e.test",
        },
        stdio: ["ignore", "pipe", "pipe"],
      },
    )

    let apiLogs = ""
    apiProcess.stdout?.on("data", (chunk) => { apiLogs += chunk.toString() })
    apiProcess.stderr?.on("data", (chunk) => { apiLogs += chunk.toString() })

    await waitForHttp(`${apiOrigin}/api/admin/session`, [401], 120000).catch((err) => {
      throw new Error(`${err.message}\nAPI logs:\n${apiLogs}`)
    })

    // Seed commerce data after API startup runs Alembic migrations.
    seedCommerceDatabase(dbUrl, fernetKey)

    webProcess = spawn(
      process.execPath,
      [NEXT_BIN, "dev", "--hostname", "127.0.0.1", "--port", String(webPort)],
      {
        cwd: WEB_ROOT,
        env: {
          ...process.env,
          ADMIN_API_ORIGIN: apiOrigin,
          NEXT_DIST_DIR: DIST_DIR,
        },
        stdio: ["ignore", "pipe", "pipe"],
      },
    )

    let webLogs = ""
    webProcess.stdout?.on("data", (chunk) => { webLogs += chunk.toString() })
    webProcess.stderr?.on("data", (chunk) => { webLogs += chunk.toString() })

    await waitForHttp(`${webOrigin}/login`, [200], 120000).catch((err) => {
      throw new Error(`${err.message}\nWeb logs:\n${webLogs}`)
    })

    browser = await chromium.launch({
      executablePath: findChromeExecutable(),
      headless: true,
    })

    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      colorScheme: "dark",
    })
    await context.addCookies([{ name: "admin_locale", value: "en", url: webOrigin }])
    const page = await context.newPage()

    const consoleErrors = []
    const pageErrors = []
    const httpErrors = []
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text())
      if (msg.type() === "warning" && /hydrat|mismatch|unique/i.test(msg.text())) {
        consoleErrors.push(`WARN: ${msg.text()}`)
      }
    })
    page.on("pageerror", (err) => pageErrors.push(err.message))
    page.on("response", (res) => {
      if (res.status() >= 400) httpErrors.push(`${res.status()} ${res.url()}`)
    })

    // 1. Login -> Dashboard Overview (Task 14 worked example: 160,000 VND / 70,000 VND)
    await page.goto(`${webOrigin}/login`, { waitUntil: "networkidle" })
    await page.fill("#email", TEST_EMAIL)
    await page.fill("#password", TEST_PASSWORD)
    await Promise.all([
      page.waitForURL("**/dashboard"),
      page.getByRole("button", { name: "Sign in" }).click(),
    ])
    await page.getByText("Net Revenue").first().waitFor()

    const overviewText = await page.locator("body").innerText()
    assert(!/sample data|dữ liệu mẫu/i.test(overviewText), "Sample-data banner must NOT appear on overview")
    assert(/160[,.]000/.test(overviewText), `Expected 160,000 VND net revenue on overview:\n${overviewText}`)
    assert(/70[,.]000/.test(overviewText), `Expected 70,000 VND gross profit on overview:\n${overviewText}`)

    // Source filters: Own Stock -> 100,000 / 30,000; Supplier Bot -> 60,000 / 40,000
    const ownTab = page.getByRole("button", { name: "Own stock", exact: true }).or(
      page.getByRole("tab", { name: /Own/i }),
    )
    if (await ownTab.count()) {
      await ownTab.first().click()
      await page.waitForTimeout(300)
      const ownText = await page.locator("body").innerText()
      assert(/100[,.]000/.test(ownText), "Own stock filter should show 100,000 VND net revenue")
      assert(/30[,.]000/.test(ownText), "Own stock filter should show 30,000 VND gross profit")

      const supTab = page.getByRole("button", { name: "Supplier bot", exact: true }).or(
        page.getByRole("tab", { name: /Supplier/i }),
      )
      await supTab.first().click()
      await page.waitForTimeout(300)
      const supText = await page.locator("body").innerText()
      assert(/60[,.]000/.test(supText), "Supplier filter should show 60,000 VND net revenue")
      assert(/40[,.]000/.test(supText), "Supplier filter should show 40,000 VND gross profit")

      const allTab = page.getByRole("button", { name: "All sources", exact: true }).or(
        page.getByRole("tab", { name: /^All sources$/i }),
      )
      await allTab.first().click()
      await page.waitForTimeout(300)
    }

    // Switch to zero-order second bot -> KPI shows 0 with no stale numbers
    const botSwitcher = page.locator('[data-slot="sidebar-header"]').getByRole("button", { name: /^Active bot:/ })
    await botSwitcher.click()
    await page.getByRole("menuitem", { name: /Zero Orders Bot/ }).click()
    await page.waitForFunction(() =>
      document.querySelector('[data-slot="sidebar-header"] [aria-label="Active bot: Zero Orders Bot"]'),
    )
    await page.waitForTimeout(400)
    const zeroBotText = await page.locator("body").innerText()
    assert(!/160[,.]000/.test(zeroBotText), "Zero-order bot must NOT show stale 160,000 VND revenue")
    assert(!/70[,.]000/.test(zeroBotText), "Zero-order bot must NOT show stale 70,000 VND profit")

    // Switch back to Bot 1
    await botSwitcher.click()
    await page.getByRole("menuitem", { name: /SUPER MAX STORE|Flagship E2E|Bot 1/i }).first().click()
    await page.getByText(/160[,.]000/).first().waitFor()

    // 2. Bot Config -> Banking: preserve leading zero, write-only secret, badge & blank after reload
    await page.goto(`${webOrigin}/dashboard/bot-config/banking`, { waitUntil: "networkidle" })
    await page.getByRole("heading", { name: "Banking & Webhook Settings" }).waitFor()
    await page.getByText("Enable automatic bank transfers", { exact: true }).click()
    await page.fill("#banking-code", "VCB")
    await page.fill("#banking-account-number", "001234567890")
    await page.fill("#banking-account-name", "E2E COMMERCE SHOP")
    await page.fill("#banking-webhook-secret", CANARY_SEPAY_SECRET)
    await page.getByRole("button", { name: "Save settings" }).first().click()
    const confirmDialog = page.getByRole("alertdialog")
    await confirmDialog.waitFor()
    await confirmDialog.getByRole("button", { name: "Confirm and save" }).click()
    await confirmDialog.waitFor({ state: "detached" })
    await page.getByText("Bank settings saved.").last().waitFor()

    await page.reload({ waitUntil: "networkidle" })
    await page.getByText("Secret configured").waitFor()
    assert.equal(await page.inputValue("#banking-account-number"), "001234567890")
    assert.equal(await page.inputValue("#banking-webhook-secret"), "")
    const bankingBody = await page.locator("body").innerText()
    assert(!bankingBody.includes(CANARY_SEPAY_SECRET), "SePay secret must never render in UI")

    // 3. Inventory: bulk import keys, verify counts update and textarea clears
    await page.goto(`${webOrigin}/dashboard/inventory`, { waitUntil: "networkidle" })
    await page.getByRole("heading", { name: "Inventory & Bulk Import" }).waitFor()
    await page.getByText("Inventory Key Pro").waitFor()
    await page.getByRole("button", { name: "Import batch" }).click()
    const importSheet = page.getByRole("dialog")
    await importSheet.waitFor()
    await importSheet.locator("#inv-unit-cost").fill("40000")
    await importSheet.locator("#inv-batch-key").fill("e2e-ui-batch-1")
    await importSheet.locator("#inv-lines").fill(`${CANARY_INV_KEY_1}\n${CANARY_INV_KEY_2}`)
    await importSheet.getByRole("button", { name: "Import batch" }).click()
    await importSheet.getByText("Imported: 2").waitFor()
    assert.equal(await importSheet.locator("#inv-lines").inputValue(), "")
    await importSheet.getByRole("button", { name: /Close|Cancel/i }).first().click().catch(async () => {
      await page.keyboard.press("Escape")
    })
    await importSheet.waitFor({ state: "detached" })
    const invRowText = await page.locator("tr", { hasText: "Inventory Key Pro" }).innerText()
    assert(/\b2\b/.test(invRowText), `Expected 2 available keys in Inventory row: ${invRowText}`)
    assert(!invRowText.includes(CANARY_INV_KEY_1), "Inventory key plaintext must never render")

    // 4. Products: verify fulfillment_mode badges & configure legacy unconfigured product
    await page.goto(`${webOrigin}/dashboard/products`, { waitUntil: "networkidle" })
    await page.getByRole("button", { name: "Legacy Unconfigured", exact: true }).waitFor()
    for (const label of ["Unconfigured", "Inventory", "Manual", "Supplier"]) {
      await page.getByText(label, { exact: true }).first().waitFor()
    }
    const legacyRow = page.locator("tr", { hasText: "Legacy Unconfigured" })
    await legacyRow.getByRole("button").last().click()
    await page.getByRole("menuitem", { name: /Edit/i }).click()
    const prodSheet = page.getByRole("dialog")
    await prodSheet.waitFor()
    const modeTrigger = prodSheet.locator('[id*="fulfillment"]').first()
    if (await modeTrigger.count()) {
      await modeTrigger.click()
      await page.getByRole("option", { name: "Manual" }).click()
      await prodSheet.getByRole("button", { name: /Save/i }).click()
      await prodSheet.waitFor({ state: "detached" })
      await page.reload({ waitUntil: "networkidle" })
      const updatedLegacyRow = await page.locator("tr", { hasText: "Legacy Unconfigured" }).innerText()
      assert(updatedLegacyRow.includes("Manual"), `Expected Legacy product to update to Manual: ${updatedLegacyRow}`)
    } else {
      await page.keyboard.press("Escape")
    }

    // 5. Customers & Wallets + Bank Review
    await page.goto(`${webOrigin}/dashboard/customers`, { waitUntil: "networkidle" })
    await page.getByRole("heading", { name: "Customers & Wallets (Per Bot)" }).waitFor()
    await page.getByText("5001").first().waitFor()
    await page.locator("tr", { hasText: "5001" }).getByRole("button", { name: "View wallet" }).click()
    const walletSheet = page.getByRole("dialog")
    await walletSheet.waitFor()
    await walletSheet.locator("#wallet-delta").fill("+50000")
    await walletSheet.locator("#wallet-reason").fill("E2E bonus credit")
    await walletSheet.getByText(/550[,.]000/).first().waitFor()
    await walletSheet.getByRole("button", { name: "Apply adjustment" }).click()
    await page.getByText("Wallet adjustment recorded.").last().waitFor()
    await page.keyboard.press("Escape")
    await walletSheet.waitFor({ state: "detached" })

    await page.getByRole("tab", { name: /Unmatched Bank Events/ }).click()
    await page.getByText("SEPAY-E2E-REV-1").waitFor()
    await page.locator("tr", { hasText: "SEPAY-E2E-REV-1" }).getByRole("button", { name: "Resolve" }).click()
    const resolveDialog = page.getByRole("alertdialog")
    await resolveDialog.waitFor()
    const resolveText = await resolveDialog.innerText()
    assert(/120[,.]000/.test(resolveText), "Resolve dialog must show read-only 120,000 VND amount")
    assert.equal(await resolveDialog.locator("input[name*='amount']").count(), 0, "Amount must be read-only")
    await resolveDialog.getByRole("button", { name: "Cancel" }).click()
    await resolveDialog.waitFor({ state: "detached" })

    // 6. Orders: filter, detail sheet (masked answers + allowed_actions), deliver manual, resend & refund
    await page.goto(`${webOrigin}/dashboard/orders`, { waitUntil: "networkidle" })
    await page.getByRole("heading", { name: "Orders" }).first().waitFor()
    await page.getByText("ORD-B").first().waitFor()

    // Open ORD-B -> verify masked answer & resend allowed
    await page.getByRole("button", { name: "ORD-B", exact: true }).click()
    const ordBSheet = page.getByRole("dialog")
    await ordBSheet.waitFor()
    await ordBSheet.getByText("a***@example.test").waitFor()
    const ordBText = await ordBSheet.innerText()
    assert(!ordBText.includes("alice@example.test"), "Customer email answer must be masked")
    assert.equal(await ordBSheet.getByRole("button", { name: "Deliver manually" }).count(), 0)
    await ordBSheet.getByRole("button", { name: "Resend delivery" }).click()
    const resendDialog = page.getByRole("alertdialog")
    await resendDialog.waitFor()
    await resendDialog.getByRole("button", { name: /Resend|Confirm/i }).last().click()
    await page.getByText("Delivery resend queued.").last().waitFor()
    await page.keyboard.press("Escape")
    await ordBSheet.waitFor({ state: "detached" })

    // Open ORD-MAN -> deliver manually, then refund it
    await page.getByRole("button", { name: "ORD-MAN", exact: true }).click()
    const ordManSheet = page.getByRole("dialog")
    await ordManSheet.waitFor()
    await ordManSheet.getByRole("button", { name: "Deliver manually" }).click()
    await page.locator("#order-deliver-content").waitFor()
    await page.fill("#order-deliver-content", CANARY_MANUAL_SECRET)
    await page.getByRole("button", { name: "Deliver order" }).click()
    await page.getByText("Order delivered manually.").last().waitFor()
    await ordManSheet.getByText("Completed").first().waitFor()

    await ordManSheet.getByRole("button", { name: "Refund" }).click()
    const refundDialog = page.getByRole("alertdialog")
    await refundDialog.waitFor()
    await refundDialog.locator("#order-refund-reason").fill("E2E post-delivery refund check")
    await refundDialog.getByRole("button", { name: /Refund|Confirm/i }).last().click()
    await page.getByText("Order refunded to customer wallet.").last().waitFor()
    await page.keyboard.press("Escape")
    await ordManSheet.waitFor({ state: "detached" })

    // 7. Bilingual (en <-> vi) & Mobile responsive (390x844)
    await context.addCookies([{ name: "admin_locale", value: "vi", url: webOrigin }])
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(`${webOrigin}/dashboard`, { waitUntil: "networkidle" })
    const viDashboardText = await page.locator("body").innerText()
    assert(/Doanh thu|Lợi nhuận|Đơn hàng/i.test(viDashboardText), "Expected Vietnamese labels on mobile dashboard")
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2)
    assert.equal(overflow, false, "Mobile dashboard (390x844) must not overflow horizontally")

    await page.goto(`${webOrigin}/dashboard/orders`, { waitUntil: "networkidle" })
    await page.getByRole("heading", { name: /Đơn hàng/i }).first().waitFor()

    assert.deepEqual(consoleErrors, [], `Console errors:\n${consoleErrors.join("\n")}\nHTTP errors:\n${httpErrors.join("\n")}`)
    assert.deepEqual(pageErrors, [], `Page errors:\n${pageErrors.join("\n")}`)
    assert.deepEqual(httpErrors, [], `HTTP errors:\n${httpErrors.join("\n")}`)

    console.log("E2E Commerce verification passed: overview, banking, inventory, products, wallets, bank review, orders, i18n, mobile.")
  } finally {
    if (browser) await browser.close().catch(() => {})
    killProcessTree(webProcess)
    killProcessTree(apiProcess)
    fs.rmSync(tempDir, { recursive: true, force: true })
    fs.rmSync(path.join(WEB_ROOT, DIST_DIR), { recursive: true, force: true })
  }
}

main().catch((error) => {
  console.error(error)
  process.exit(1)
})

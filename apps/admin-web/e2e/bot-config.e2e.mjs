import assert from "node:assert/strict"
import { execFileSync, spawn } from "node:child_process"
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
const DIST_DIR = ".next-e2e-botconfig"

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

async function saveScreenshot(page, name) {
  const dir = process.env.E2E_SCREENSHOT_DIR
  if (!dir) return
  fs.mkdirSync(dir, { recursive: true })
  await page.screenshot({ path: path.join(dir, name), fullPage: false })
}

async function main() {
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "telebot-e2e-botconfig-"))
  const dbPath = path.join(tempDir, "e2e.db").replace(/\\/g, "/")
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
      `from telebot_studio.admin_api.auth import hash_password; print(hash_password("${TEST_PASSWORD}"))`,
    ],
    { cwd: REPO_ROOT, encoding: "utf8" }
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
        "telebot_studio.admin_api.app:create_default_app",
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
          DATABASE_URL: `sqlite+aiosqlite:///${dbPath}`,
          OWNER_TELEGRAM_ID: "9999",
          ADMIN_EMAIL: TEST_EMAIL,
          ADMIN_PASSWORD_HASH: passwordHash,
          ADMIN_WEB_ORIGIN: webOrigin,
        },
        stdio: ["ignore", "pipe", "pipe"],
      }
    )

    let apiLogs = ""
    apiProcess.stdout?.on("data", (chunk) => { apiLogs += chunk.toString() })
    apiProcess.stderr?.on("data", (chunk) => { apiLogs += chunk.toString() })

    await waitForHttp(`${apiOrigin}/api/admin/session`, [401]).catch((err) => {
      throw new Error(`${err.message}\nAPI logs:\n${apiLogs}`)
    })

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
      }
    )

    let webLogs = ""
    webProcess.stdout?.on("data", (chunk) => { webLogs += chunk.toString() })
    webProcess.stderr?.on("data", (chunk) => { webLogs += chunk.toString() })

    await waitForHttp(`${webOrigin}/login`, [200], 60000).catch((err) => {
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

    // 1. Login
    await page.goto(`${webOrigin}/login`, { waitUntil: "networkidle" })
    await page.fill("#email", TEST_EMAIL)
    await page.fill("#password", TEST_PASSWORD)
    await Promise.all([
      page.waitForURL("**/dashboard/categories**"),
      page.getByRole("button", { name: "Sign in" }).click(),
    ])

    // 2. Open collapsible "Bot Config" in sidebar and navigate to "Bot & Source"
    const botConfigTrigger = page.getByRole("button", { name: "Bot Config", exact: true })
    await botConfigTrigger.waitFor()
    await botConfigTrigger.click()
    const botSourceLink = page.getByRole("link", { name: "Bot & Source", exact: true })
    await botSourceLink.waitFor()
    await Promise.all([
      page.waitForURL("**/dashboard/bot-config/bot-source**"),
      botSourceLink.click(),
    ])
    await page.getByRole("heading", { name: "Bot Configuration" }).waitFor()
    await page.locator("#bot-token").waitFor()

    // 3. Test BOT_TOKEN toggle, Test Telegram, and Markup live pricing preview
    await page.fill("#bot-token", "123456789:AAH_test_valid_bot_token_value")
    assert.equal(await page.getAttribute("#bot-token", "type"), "password")
    await page.getByRole("button", { name: "Show BOT_TOKEN" }).click()
    assert.equal(await page.getAttribute("#bot-token", "type"), "text")
    await page.getByRole("button", { name: "Test Telegram" }).click()
    await page.getByText("Telegram bot token format verified (frontend preview).").last().waitFor()
    await page.getByText("Verified", { exact: true }).waitFor()

    await page.fill("#owner-telegram-id", "555666777")
    await page.fill("#markup-percent", "15")
    await page.getByText(/115\.000 VND selling/).waitFor()

    // 4. Connect Supplier Source via Sheet + Sync
    await page.getByRole("button", { name: "Connect source" }).click()
    await page.fill("#source-name", "Supplier Master")
    await page.fill("#source-api-url", "https://master.supplier.example")
    await page.fill("#source-api-key", "sk_live_demo_9988")
    await page.getByRole("dialog").getByRole("button", { name: "Connect source" }).click()
    await page.getByRole("dialog").waitFor({ state: "detached" })
    await page.getByText("Supplier Master", { exact: true }).waitFor()
    await page.getByText("1 connected", { exact: true }).waitFor()
    await saveScreenshot(page, "bc-01-bot-source-top.png")

    // 5. Channel, switches, and Base Currency radio group
    await page.fill("#channel-link", "https://t.me/mmo_ai_free_today")
    await page.fill("#topic-id", "12")
    await page.fill("#chat-id", "@mmo_ai_free_today")
    await page.getByText("Require joining Channel / Group", { exact: true }).click()
    await page.locator("label[for='currency-usd-only']").click()
    await page.getByText("USD only", { exact: true }).waitFor()
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
    await page.waitForTimeout(200)
    await saveScreenshot(page, "bc-02-bot-source-bottom.png")

    // Save config and verify persistence across reload
    await page.getByRole("button", { name: "Save configuration" }).click()
    await page.getByText("Bot configuration saved locally (frontend preview).").last().waitFor()
    await page.reload({ waitUntil: "networkidle" })
    assert.equal(await page.inputValue("#markup-percent"), "15")
    await page.getByText("Supplier Master", { exact: true }).waitFor()
    await page.getByText("USD only", { exact: true }).waitFor()

    // 6. Collapse sidebar to icons (sidebar-07) and use dropdown menu to switch to Shop & Content
    await page.evaluate(() => window.scrollTo(0, 0))
    await page.locator('[data-slot="sidebar-trigger"]').click()
    await page.waitForFunction(() => {
      const el = document.querySelector('[data-slot="sidebar"]')
      return el?.getAttribute("data-state") === "collapsed"
    })
    await page.waitForTimeout(250)
    await saveScreenshot(page, "bc-03-sidebar-collapsed.png")

    await page.getByRole("button", { name: "Bot Config", exact: true }).click()
    const shopMenuItem = page.getByRole("menuitem", { name: "Shop & Content" })
    await shopMenuItem.waitFor()
    await Promise.all([
      page.waitForURL("**/dashboard/bot-config/shop-content**"),
      shopMenuItem.click(),
    ])
    await page.locator("#shop-name").waitFor()

    // Expand sidebar back
    await page.locator('[data-slot="sidebar-trigger"]').click()
    await page.waitForFunction(() => {
      const el = document.querySelector('[data-slot="sidebar"]')
      return el?.getAttribute("data-state") === "expanded"
    })

    // 7. Shop & Content interactions: Shop name, Tagline Bold + Emoji, Templates Tabs & Variables
    await page.fill("#shop-name", "DEMO SHOP VIP")
    await page.fill("#zalo-support", "0909123456")
    await page.fill("#shop-tagline", "Fast digital delivery ")
    await page.getByRole("button", { name: "Insert emoji into Tagline" }).click()
    await page.getByRole("textbox", { name: "Search emoji" }).fill("rocket")
    await page.getByRole("button", { name: "rocket" }).first().click()
    await page.locator('[data-slot="popover-content"]').waitFor({ state: "detached" })
    assert.equal(await page.inputValue("#shop-tagline"), "Fast digital delivery 🚀")
    await saveScreenshot(page, "bc-04-shop-content.png")

    await page.getByRole("tab", { name: "Phone number" }).click()
    await page.locator("#template-phone-vi").click()
    await page.getByRole("button", { name: "{order_code}", exact: true }).click()
    const phoneTemplateVi = await page.inputValue("#template-phone-vi")
    assert(phoneTemplateVi.includes("{order_code}"))
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
    await page.waitForTimeout(200)
    await saveScreenshot(page, "bc-05-shop-templates.png")

    await page.getByRole("button", { name: "Save changes" }).click()
    await page.getByText("Bot configuration saved locally (frontend preview).").last().waitFor()

    assert.deepEqual(consoleErrors, [], `Console errors:\n${consoleErrors.join("\n")}`)
    assert.deepEqual(pageErrors, [], `Page errors:\n${pageErrors.join("\n")}`)
    assert.deepEqual(httpErrors, [], `HTTP errors:\n${httpErrors.join("\n")}`)

    console.log("E2E Bot Config verification passed: sidebar-07 icon collapse, Bot & Source, Shop & Content, Emoji Picker, persistence.")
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

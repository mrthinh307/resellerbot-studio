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
const DIST_DIR = ".next-e2e"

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

async function waitForVisibleRowCount(page, tableLabel, expectedCount) {
  try {
    await page.waitForFunction(
      ([label, count]) => {
        const tables = Array.from(document.querySelectorAll(`table[aria-label="${label}"]`))
        const visibleTable = tables.find((table) => table.offsetParent !== null)
        if (!visibleTable) return false
        return visibleTable.querySelectorAll("tbody tr").length === count
      },
      [tableLabel, expectedCount]
    )
  } catch (err) {
    const snapshot = await page.evaluate((label) => {
      const tables = Array.from(document.querySelectorAll(`table[aria-label="${label}"]`))
      return tables.map((t) => ({
        visible: t.offsetParent !== null,
        rows: t.querySelectorAll("tbody tr").length,
        text: t.innerText,
      }))
    }, tableLabel)
    throw new Error(`${err.message}\nTable snapshot for "${tableLabel}": ${JSON.stringify(snapshot)}`)
  }
}

async function waitForFirstRowNameChange(page, tableLabel, previousName) {
  await page.waitForFunction(
    ([label, prev]) => {
      const tables = Array.from(document.querySelectorAll(`table[aria-label="${label}"]`))
      const visibleTable = tables.find((table) => table.offsetParent !== null)
      const firstCell = visibleTable?.querySelector("tbody tr td:nth-child(3)")
      return Boolean(firstCell && firstCell.textContent?.trim() !== prev)
    },
    [tableLabel, previousName]
  )
}

async function dragRowByHandles(page, sourceHandle, targetHandle) {
  const sourceBox = await sourceHandle.boundingBox()
  const targetBox = await targetHandle.boundingBox()
  assert(sourceBox && targetBox, "Drag handle bounding box not found")
  const startX = sourceBox.x + sourceBox.width / 2
  const startY = sourceBox.y + sourceBox.height / 2
  const endX = targetBox.x + targetBox.width / 2
  const endY = targetBox.y + targetBox.height / 2 + 4

  await page.mouse.move(startX, startY)
  await page.mouse.down()
  await page.mouse.move(startX, startY + 8, { steps: 4 })
  await page.mouse.move(endX, endY, { steps: 12 })
  await page.mouse.up()
}

async function saveScreenshot(page, name) {
  const dir = process.env.E2E_SCREENSHOT_DIR
  if (!dir) return
  fs.mkdirSync(dir, { recursive: true })
  await page.screenshot({ path: path.join(dir, name), fullPage: false })
}

async function main() {
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "resellerbot-e2e-"))
  const dbPath = path.join(tempDir, "e2e.db").replace(/\\/g, "/")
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
        "resellerbot_studio.admin_api.app:create_default_app",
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
          APP_ENCRYPTION_KEY: fernetKey,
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
    await context.addCookies([{ name: "admin_locale", value: "en", url: webOrigin }])
    const page = await context.newPage()

    const consoleErrors = []
    const pageErrors = []
    const serverErrors = []
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text())
    })
    page.on("pageerror", (err) => pageErrors.push(err.message))
    page.on("response", (res) => {
      if (res.status() >= 400) serverErrors.push(`${res.status()} ${res.url()}`)
    })

    // 1. Login
    await page.goto(`${webOrigin}/login`, { waitUntil: "networkidle" })
    await page.fill("#email", TEST_EMAIL)
    await page.fill("#password", TEST_PASSWORD)
    await Promise.all([
      page.waitForURL("**/dashboard"),
      page.getByRole("button", { name: "Sign in" }).click(),
    ])
    await Promise.all([
      page.waitForURL("**/dashboard/categories**"),
      page.getByRole("link", { name: "Categories", exact: true }).click(),
    ])
    await page.getByRole("table", { name: "Product categories" }).waitFor()

    // 2. Create Category 1 with Telegram Emoji Picker
    await page.getByRole("button", { name: "Add category" }).click()
    await page.fill("#category-name-en", "AI Tools ")
    await page.getByRole("button", { name: "Insert emoji into English name" }).first().click()
    const emojiSearch = page.getByRole("textbox", { name: "Search emoji" })
    await emojiSearch.waitFor()
    await emojiSearch.fill("rocket")
    const rocketButton = page.getByRole("button", { name: "rocket" }).first()
    await rocketButton.waitFor()
    await saveScreenshot(page, "01-emoji-picker.png")
    await rocketButton.click()
    assert.equal(await page.inputValue("#category-name-en"), "AI Tools 🚀")

    await page.fill("#category-name-vi", "Công cụ AI ")
    await page.getByRole("button", { name: "Insert emoji into Vietnamese name" }).click()
    await page.getByRole("textbox", { name: "Search emoji" }).fill("rocket")
    await page.getByRole("button", { name: "rocket" }).first().click()
    assert.equal(await page.inputValue("#category-name-vi"), "Công cụ AI 🚀")

    await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click()
    await page.getByText("Category created and hidden until published.").last().waitFor()

    // Switch back to All categories and create 2 more categories
    await page.getByRole("tab", { name: /All categories/ }).click()
    await page.getByRole("button", { name: "AI Tools 🚀", exact: true }).waitFor()

    for (const [en, vi] of [
      ["Design Kits", "Bộ Thiết Kế"],
      ["Automation", "Tự Động Hóa"],
    ]) {
      await page.getByRole("button", { name: "Add category" }).click()
      await page.fill("#category-name-en", en)
      await page.fill("#category-name-vi", vi)
      await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click()
      await page.getByText("Category created and hidden until published.").last().waitFor()
    }

    await page.getByRole("tab", { name: /All categories/ }).click()
    await page.getByRole("button", { name: "Automation", exact: true }).waitFor()

    // Verify tab counts
    const allTabText = await page.getByRole("tab", { name: /All categories/ }).innerText()
    const hiddenTabText = await page.getByRole("tab", { name: /Hidden/ }).innerText()
    assert(allTabText.includes("3"), `Expected All count 3, got: ${allTabText}`)
    assert(hiddenTabText.includes("3"), `Expected Hidden count 3, got: ${hiddenTabText}`)

    // 3. Search + reload URL persistence
    const categorySearch = page.getByLabel("Search categories")
    await categorySearch.fill("AI Tools")
    await page.waitForFunction(() => window.location.search.includes("q=AI+Tools"))
    await waitForVisibleRowCount(page, "Product categories", 1)
    await page.reload({ waitUntil: "networkidle" })
    await page.getByRole("button", { name: "AI Tools 🚀", exact: true }).waitFor()
    assert.equal(await page.getByLabel("Search categories").inputValue(), "AI Tools")
    await page.getByRole("button", { name: "Clear search" }).click()
    await waitForVisibleRowCount(page, "Product categories", 3)

    // 4. Inline Display order edit on Automation -> set to 5
    const autoOrderInput = page.getByRole("spinbutton", { name: "Display order for Automation" })
    await autoOrderInput.fill("5")
    await autoOrderInput.press("Enter")
    await page.getByText("Display order updated.").last().waitFor()

    // 5. Drag-and-drop reorder first two categories
    const categoriesTable = page.getByRole("table", { name: "Product categories" })
    const categoryRows = categoriesTable.locator("tbody tr")
    const firstCatNameBefore = await categoryRows.nth(0).locator("td").nth(2).innerText()
    await dragRowByHandles(
      page,
      categoryRows.nth(0).getByRole("button", { name: "Drag to reorder" }),
      categoryRows.nth(1).getByRole("button", { name: "Drag to reorder" })
    )
    await page.getByText("Display order updated.").last().waitFor()
    await waitForFirstRowNameChange(page, "Product categories", firstCatNameBefore.trim())

    // 6. Multi-select bulk Publish
    await page.getByRole("checkbox", { name: "Select all categories on this page" }).click()
    await page.getByText("3 / 3 rows selected.").waitFor()
    await page.getByRole("button", { name: "Publish", exact: true }).click()
    await page.getByRole("button", { name: "Publish selected" }).click()
    await page.getByText("3 categories published.").waitFor()
    await page.waitForFunction(() => {
      const tabs = Array.from(document.querySelectorAll('[role="tab"]'))
      const pub = tabs.find((t) => t.textContent?.includes("Published") && t.offsetParent !== null)
      return Boolean(pub && pub.textContent?.includes("3"))
    })
    await saveScreenshot(page, "02-categories.png")

    // 7. Navigate to Products via sidebar
    await Promise.all([
      page.waitForURL("**/dashboard/products**"),
      page.getByRole("link", { name: "Products", exact: true }).click(),
    ])
    await page.getByRole("table", { name: "Products" }).waitFor()

    // Create Product 1 with Emoji Picker in name and description
    await page.getByRole("button", { name: "Add product" }).click()
    await page.locator("#product-category").click()
    await page.getByRole("option", { name: "AI Tools 🚀" }).click()
    await page.fill("#product-name-en", "Prompt Pack ")
    await page.getByRole("button", { name: "Insert emoji into English name" }).first().click()
    await page.getByRole("textbox", { name: "Search emoji" }).fill("zap")
    await page.getByRole("button", { name: "high voltage" }).first().click()
    assert.equal(await page.inputValue("#product-name-en"), "Prompt Pack ⚡")

    await page.fill("#product-name-vi", "Bộ Prompt ")
    await page.getByRole("button", { name: "Insert emoji into Vietnamese name" }).first().click()
    await page.getByRole("textbox", { name: "Search emoji" }).fill("zap")
    await page.getByRole("button", { name: "high voltage" }).first().click()

    await page.fill("#product-price-vnd", "125000")
    await page.fill("#product-description-en", "Instant digital code ")
    await page.getByRole("button", { name: "Insert emoji into English name" }).nth(1).click()
    await page.getByRole("textbox", { name: "Search emoji" }).fill("package")
    await page.getByRole("button", { name: "package" }).first().click()

    await saveScreenshot(page, "03-product-form.png")
    await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click()
    await page.getByText("Product created and hidden until published.").last().waitFor()

    // Create Product 2 in Design Kits
    await page.getByRole("button", { name: "Add product" }).click()
    await page.locator("#product-category").click()
    await page.getByRole("option", { name: "Design Kits" }).click()
    await page.fill("#product-name-en", "Design Bundle")
    await page.fill("#product-name-vi", "Gói Thiết Kế")
    await page.fill("#product-price-vnd", "250000")
    await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click()
    await page.getByText("Product created and hidden until published.").last().waitFor()

    await page.getByRole("tab", { name: /All products/ }).click()
    await page.getByRole("button", { name: "Prompt Pack ⚡", exact: true }).waitFor()
    await page.getByRole("button", { name: "Design Bundle", exact: true }).waitFor()

    // Verify category filter + reload persistence
    await page.locator("#product-category-filter").click()
    await page.getByRole("option", { name: "Design Kits" }).click()
    await page.waitForFunction(() => window.location.search.includes("categoryId="))
    await waitForVisibleRowCount(page, "Products", 1)
    await page.reload({ waitUntil: "networkidle" })
    await page.getByRole("button", { name: "Design Bundle", exact: true }).waitFor()
    await page.locator("#product-category-filter").click()
    await page.getByRole("option", { name: "All categories" }).click()
    await waitForVisibleRowCount(page, "Products", 2)

    // Test product search + clear
    const productSearch = page.getByLabel("Search products")
    await productSearch.fill("Bundle")
    await page.waitForFunction(() => window.location.search.includes("q=Bundle"))
    await waitForVisibleRowCount(page, "Products", 1)
    await page.getByRole("button", { name: "Clear search" }).click()
    await waitForVisibleRowCount(page, "Products", 2)

    // Test Product Stock Filter (#product-stock-filter)
    await page.getByRole("button", { name: "Design Bundle", exact: true }).click()
    await page.fill("#product-stock-quantity", "0")
    await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click()
    await page.getByText("Product saved.").last().waitFor()

    await page.locator("#product-stock-filter").click()
    await page.getByRole("option", { name: "Out of stock" }).click()
    await page.waitForFunction(() => window.location.search.includes("stock=out_of_stock"))
    await waitForVisibleRowCount(page, "Products", 1)
    await page.getByRole("button", { name: "Design Bundle", exact: true }).waitFor()
    await page.reload({ waitUntil: "networkidle" })
    await page.getByRole("button", { name: "Design Bundle", exact: true }).waitFor()
    await waitForVisibleRowCount(page, "Products", 1)

    await page.locator("#product-stock-filter").click()
    await page.getByRole("option", { name: "In stock" }).click()
    await page.waitForFunction(() => window.location.search.includes("stock=in_stock"))
    await waitForVisibleRowCount(page, "Products", 1)
    await page.getByRole("button", { name: "Prompt Pack ⚡", exact: true }).waitFor()
    assert.equal(await page.getByRole("button", { name: "Design Bundle", exact: true }).count(), 0)

    await page.locator("#product-stock-filter").click()
    await page.getByRole("option", { name: "All stock" }).click()
    await page.waitForFunction(() => !window.location.search.includes("stock="))
    await waitForVisibleRowCount(page, "Products", 2)

    // Inline Display order edit on Design Bundle + Drag-and-drop reorder
    const bundleOrderInput = page.getByRole("spinbutton", { name: "Display order for Design Bundle" })
    await bundleOrderInput.fill("2")
    await bundleOrderInput.press("Enter")
    await page.getByText("Display order updated.").last().waitFor()

    const productsTable = page.getByRole("table", { name: "Products" })
    const productRows = productsTable.locator("tbody tr")
    const firstProdBefore = await productRows.nth(0).locator("td").nth(2).innerText()
    await dragRowByHandles(
      page,
      productRows.nth(0).getByRole("button", { name: "Drag to reorder" }),
      productRows.nth(1).getByRole("button", { name: "Drag to reorder" })
    )
    await page.getByText("Display order updated.").last().waitFor()
    await waitForFirstRowNameChange(page, "Products", firstProdBefore.trim())

    // Multi-select bulk Publish on products
    await page.getByRole("checkbox", { name: "Select all products on this page" }).click()
    await page.getByText("2 / 2 rows selected.").waitFor()
    await page.getByRole("button", { name: "Publish", exact: true }).click()
    await page.getByRole("button", { name: "Publish selected" }).click()
    await page.getByText("2 products published.").waitFor()
    await saveScreenshot(page, "04-products.png")

    // 8. Cross-screen verification: Category product_count, click-through filter, and cascade delete
    await Promise.all([
      page.waitForURL("**/dashboard/categories**"),
      page.getByRole("link", { name: "Categories", exact: true }).click(),
    ])
    const aiRow = categoriesTable.locator("tbody tr", { hasText: "AI Tools 🚀" })
    await aiRow.getByText("1 product").waitFor()

    // Click "1 product" link badge -> navigates to /dashboard/products?categoryId=...
    await Promise.all([
      page.waitForURL("**/dashboard/products?categoryId=*"),
      aiRow.getByRole("link", { name: "1 product" }).click(),
    ])
    await page.getByRole("button", { name: "Prompt Pack ⚡", exact: true }).waitFor()

    // Return to Categories and cascade-delete AI Tools 🚀 (while it still contains 1 product)
    await Promise.all([
      page.waitForURL("**/dashboard/categories**"),
      page.getByRole("link", { name: "Categories", exact: true }).click(),
    ])
    const aiRowCascade = categoriesTable.locator("tbody tr", { hasText: "AI Tools 🚀" })
    await aiRowCascade.getByText("1 product").waitFor()
    await aiRowCascade.getByRole("button", { name: "Actions for AI Tools 🚀" }).click()
    await page.getByRole("menuitem", { name: "Delete" }).click()
    await page.getByText(/will also be permanently deleted/i).waitFor()
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete", exact: true }).click()
    await page.getByText("Category deleted.").waitFor()
    await page.getByRole("button", { name: "AI Tools 🚀", exact: true }).waitFor({ state: "detached" })

    // Verify Prompt Pack ⚡ was cascade-deleted while Design Bundle remains
    await Promise.all([
      page.waitForURL("**/dashboard/products**"),
      page.getByRole("link", { name: "Products", exact: true }).click(),
    ])
    await page.getByRole("button", { name: "Design Bundle", exact: true }).waitFor()
    await waitForVisibleRowCount(page, "Products", 1)
    assert.equal(await page.getByRole("button", { name: "Prompt Pack ⚡", exact: true }).count(), 0)

    assert.deepEqual(serverErrors, [], `HTTP errors:\n${serverErrors.join("\n")}`)
    assert.deepEqual(consoleErrors, [], `Console errors:\n${consoleErrors.join("\n")}`)
    assert.deepEqual(pageErrors, [], `Page errors:\n${pageErrors.join("\n")}`)

    console.log("E2E catalog verification passed: login, emoji picker, categories, products, stock filter, reorder, bulk actions, cascade delete.")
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

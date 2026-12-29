#!/usr/bin/env node
/**
 * Zero-dependency E2E browser test & 5-screenshot capture for HardTech Atlas via Chrome CDP.
 */
import { spawn } from "node:child_process";
import { writeFileSync, mkdirSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SHOT_DIR = path.join(ROOT, "screenshots");
mkdirSync(SHOT_DIR, { recursive: true });

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = http.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const p = srv.address().port;
      srv.close(() => resolve(p));
    });
    srv.on("error", reject);
  });
}

async function waitForJson(url, retries = 40) {
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(url);
      if (res.ok) return res.json();
    } catch {}
    await sleep(150);
  }
  throw new Error("Timed out waiting for " + url);
}

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.consoleErrors = [];
    this.exceptions = [];
  }
  async connect() {
    await new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data.toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
      } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
        this.consoleErrors.push(msg.params.args.map((a) => a.value || a.description || "").join(" "));
      } else if (msg.method === "Runtime.exceptionThrown") {
        this.exceptions.push(msg.params.exceptionDetails.text + " " + (msg.params.exceptionDetails.exception?.description || ""));
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(expression) {
    const res = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (res.exceptionDetails) {
      throw new Error("Eval error: " + (res.exceptionDetails.exception?.description || res.exceptionDetails.text));
    }
    return res.result?.value;
  }
  async screenshot(filename, opts = {}) {
    const res = await this.send("Page.captureScreenshot", { format: "png", ...opts });
    writeFileSync(path.join(SHOT_DIR, filename), Buffer.from(res.data, "base64"));
  }
  close() { this.ws.close(); }
}

const httpPort = await getFreePort();
const cdpPort = await getFreePort();

const server = spawn("python3", ["-m", "http.server", String(httpPort), "--bind", "127.0.0.1"], {
  cwd: ROOT,
  stdio: "ignore",
});

const chrome = spawn("google-chrome", [
  "--headless=new",
  "--no-sandbox",
  "--disable-gpu",
  "--disable-dev-shm-usage",
  "--remote-debugging-port=" + cdpPort,
  "--window-size=1440,960",
  "about:blank",
], { stdio: "ignore" });

let cdp;
try {
  const targets = await waitForJson("http://127.0.0.1:" + cdpPort + "/json/list");
  const pageTarget = targets.find((t) => t.type === "page") || targets[0];
  cdp = new CDPClient(pageTarget.webSocketDebuggerUrl);
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 960, deviceScaleFactor: 2, mobile: false });

  // 1. Load via HTTP
  await cdp.send("Page.navigate", { url: "http://127.0.0.1:" + httpPort + "/index.html" });
  await sleep(900);

  const initInfo = await cdp.eval(`({
    title: document.getElementById("trackTitle").textContent,
    tabCount: document.querySelectorAll(".track-tab").length,
    cardCount: document.querySelectorAll(".node-card").length,
    svgPaths: document.querySelectorAll(".dep-path").length,
    updatesBadge: document.getElementById("updatesCountBadge").textContent
  })`);
  console.log("HTTP Init:", JSON.stringify(initInfo));

  // Screenshot 1: Overview Topology (T01)
  await cdp.screenshot("01_overview_topology.png");

  // 2. Test switching all 5 tracks
  const trackCounts = [];
  for (let i = 0; i < 5; i++) {
    await cdp.eval(`document.querySelectorAll(".track-tab")[${i}].click()`);
    await sleep(220);
    const tc = await cdp.eval(`({
      code: document.getElementById("trackCode").textContent,
      cards: document.querySelectorAll(".node-card").length,
      paths: document.querySelectorAll(".dep-path").length
    })`);
    trackCounts.push(tc);
  }
  console.log("All 5 Tracks:", JSON.stringify(trackCounts));

  // 3. Test Global Search for PEEK, CPO, 灵巧手, 刻蚀
  const searchResults = {};
  for (const q of ["PEEK", "CPO", "灵巧手", "刻蚀"]) {
    const cnt = await cdp.eval(`(() => {
      const inp = document.getElementById("globalSearch");
      inp.value = ${JSON.stringify(q)};
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      return document.querySelectorAll(".search-result-item").length;
    })()`);
    searchResults[q] = cnt;
  }
  await cdp.eval(`document.getElementById("searchClear").click()`);
  console.log("Global Search Hits:", JSON.stringify(searchResults));

  // 4. Test Filter Hot-zone Highlight on T05 (already on T05!)
  await cdp.eval(`(() => {
    document.querySelector('.chip-row[data-filter="domesticStatus"] .chip[data-value="深度卡脖子"]').click();
    document.querySelector('.chip-row[data-filter="vcOpportunity"] .chip[data-value="黄金切入"]').click();
  })()`);
  await sleep(300);
  const filterInfo = await cdp.eval(`({
    counter: document.getElementById("matchCounter").textContent,
    hot: document.querySelectorAll(".node-card.filter-hot").length,
    dim: document.querySelectorAll(".node-card.filter-dim").length
  })`);
  console.log("Filter Hot-zone (T05):", JSON.stringify(filterInfo));
  await cdp.screenshot("02_filter_hotzone.png");

  // Reset filters
  await cdp.eval(`document.getElementById("resetFiltersBtn").click()`);
  await sleep(200);

  // 5. Open Deep-Dive Drawer on T02 Silicon Photonics / CPO (has signal + cross-track link!)
  await cdp.eval(`(() => {
    document.querySelector('.track-tab[data-track="liquid-cooling-optics"]').click();
  })()`);
  await sleep(250);
  await cdp.eval(`document.querySelector('.node-card[data-node-id="lco-silicon-cpo"]').click()`);
  await sleep(350);
  const drawerInfo = await cdp.eval(`({
    open: document.getElementById("nodeDrawer").classList.contains("open"),
    title: document.getElementById("drawerTitle").textContent,
    sections: document.querySelectorAll("#drawerBody .detail-section").length,
    crossLinks: document.querySelectorAll("#drawerBody .cross-link-btn").length,
    signals: document.querySelectorAll("#drawerBody .signal-card").length
  })`);
  console.log("Node Drawer:", JSON.stringify(drawerInfo));
  await cdp.screenshot("03_node_drawer.png");

  // Test Cross-track jump from CPO -> CoWoS
  await cdp.eval(`document.querySelector("#drawerBody .cross-link-btn").click()`);
  await sleep(300);
  const jumpInfo = await cdp.eval(`({
    trackCode: document.getElementById("trackCode").textContent,
    drawerTitle: document.getElementById("drawerTitle").textContent
  })`);
  console.log("Cross-track Jump:", JSON.stringify(jumpInfo));

  // Test Updates Feed Drawer + Jump
  await cdp.eval(`document.getElementById("openUpdatesBtn").click()`);
  await sleep(300);
  const feedInfo = await cdp.eval(`({
    open: document.getElementById("updatesDrawer").classList.contains("open"),
    cards: document.querySelectorAll("#updatesBody .signal-card").length
  })`);
  console.log("Updates Feed:", JSON.stringify(feedInfo));
  await cdp.eval(`document.getElementById("closeUpdatesBtn").click()`);
  await sleep(200);

  // 6. Switch to Matrix View (All 5 tracks = 50 rows)
  await cdp.eval(`(() => {
    document.getElementById("viewMatrixBtn").click();
    document.getElementById("matrixScopeAll").click();
  })()`);
  await sleep(300);
  const matrixInfo = await cdp.eval(`({
    rows: document.querySelectorAll("#matrixBody tr[data-node]").length,
    counter: document.getElementById("matchCounter").textContent
  })`);
  console.log("Matrix View:", JSON.stringify(matrixInfo));
  await cdp.screenshot("04_matrix_view.png");

  // Test Export triggers (ensure zero exceptions)
  await cdp.eval(`(() => {
    document.getElementById("exportToggleBtn").click();
    document.getElementById("exportMdBtn").click();
    document.getElementById("exportToggleBtn").click();
    document.getElementById("exportJsonBtn").click();
  })()`);
  await sleep(200);

  // 7. Mobile Responsive View (390x844)
  await cdp.eval(`document.getElementById("viewTopologyBtn").click()`);
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(350);
  const mobileInfo = await cdp.eval(`({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 2
  })`);
  console.log("Mobile Layout:", JSON.stringify(mobileInfo));
  await cdp.screenshot("05_mobile_responsive.png");

  // 8. Offline file:// zero-CORS test
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 960, deviceScaleFactor: 1, mobile: false });
  await cdp.send("Page.navigate", { url: "file://" + path.join(ROOT, "index.html") });
  await sleep(700);
  const fileInfo = await cdp.eval(`({
    protocol: window.location.protocol,
    tabs: document.querySelectorAll(".track-tab").length,
    cards: document.querySelectorAll(".node-card").length,
    updates: document.getElementById("updatesCountBadge").textContent
  })`);
  console.log("Offline file:// Test:", JSON.stringify(fileInfo));

  console.log("Console Errors:", cdp.consoleErrors.length, cdp.consoleErrors);
  console.log("Uncaught Exceptions:", cdp.exceptions.length, cdp.exceptions);

  if (cdp.consoleErrors.length > 0 || cdp.exceptions.length > 0) {
    process.exitCode = 1;
  }
} finally {
  if (cdp) cdp.close();
  chrome.kill("SIGTERM");
  server.kill("SIGTERM");
}

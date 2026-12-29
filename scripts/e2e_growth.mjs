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
const server = spawn("python3", ["-m", "http.server", String(httpPort), "--bind", "127.0.0.1"], { cwd: ROOT, stdio: "ignore" });
const chrome = spawn("google-chrome", ["--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--remote-debugging-port=" + cdpPort, "--window-size=1280,800", "about:blank"], { stdio: "ignore" });

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; console.log("PASS", name, detail === undefined ? "" : JSON.stringify(detail)); }
  else { fail++; console.log("FAIL", name, detail === undefined ? "" : JSON.stringify(detail)); }
}
const overflowExpr = `({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth, overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1, bodyOverflow: document.body.scrollWidth > document.documentElement.clientWidth + 1 })`;

let cdp;
try {
  const targets = await waitForJson("http://127.0.0.1:" + cdpPort + "/json/list");
  const pageTarget = targets.find((t) => t.type === "page") || targets[0];
  cdp = new CDPClient(pageTarget.webSocketDebuggerUrl);
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");

  for (const vp of [{ w: 1280, h: 800, mobile: false }, { w: 390, h: 844, mobile: true }]) {
    const tag = vp.w + "x" + vp.h;
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: vp.w, height: vp.h, deviceScaleFactor: vp.mobile ? 2 : 1, mobile: vp.mobile });
    await cdp.send("Page.navigate", { url: "http://127.0.0.1:" + httpPort + "/index.html?vp=" + tag });
    await sleep(1000);
    const init = await cdp.eval(`({ tabs: document.querySelectorAll(".track-tab").length, ids: [...document.querySelectorAll(".track-tab")].map(b => b.dataset.track), growthBtn: !!document.getElementById("openGrowthBtn") })`);
    check(tag + " 8 track tabs", init.tabs === 8, init.ids);
    check(tag + " growth button present", init.growthBtn);
    const tracks = ["aerospace-commercial", "medtech-biotech", "industrial-software-eda"];
    for (const tid of tracks) {
      const info = await cdp.eval(`(() => { document.querySelector('.track-tab[data-track="${tid}"]').click(); return { code: document.getElementById("trackCode").textContent, cards: document.querySelectorAll(".node-card").length }; })()`);
      await sleep(300);
      check(tag + " switch " + tid, info.cards >= 9, info);
      const ov = await cdp.eval(overflowExpr);
      check(tag + " no horizontal overflow on " + tid, !ov.overflow && !ov.bodyOverflow, ov);
    }
    // node drawer with ecosystem section: pick med-biopharma
    const drawer = await cdp.eval(`(() => {
      document.querySelector('.track-tab[data-track="medtech-biotech"]').click();
      const card = document.querySelector('.node-card[data-node-id="med-biopharma"]');
      card.click();
      return true;
    })()`);
    await sleep(400);
    const d = await cdp.eval(`(() => {
      const det = document.getElementById("ecoDetails");
      if (det && !det.open) det.open = true;
      return {
        open: document.getElementById("nodeDrawer").classList.contains("open"),
        eco: !!det,
        rows: document.querySelectorAll("#ecoList .eco-row").length,
        summary: det ? det.querySelector(".eco-summary").textContent.trim() : "",
        linked: document.querySelectorAll(".company-tag-linked").length,
        boards: [...new Set([...document.querySelectorAll("#ecoList .board-badge")].map(e => e.textContent))],
        href: (document.querySelector("#ecoList .eco-row") || {}).href || ""
      };
    })()`);
    check(tag + " drawer ecosystem section", d.open && d.eco && d.rows > 0, d);
    check(tag + " curated listed companies link CNINFO", d.linked > 0, d.linked);
    check(tag + " ecosystem rows link CNINFO", /cninfo\.com\.cn/.test(d.href), d.href);
    const search = await cdp.eval(`(() => {
      const inp = document.getElementById("ecoSearch");
      inp.value = "迈威"; inp.dispatchEvent(new Event("input"));
      const shown = [...document.querySelectorAll("#ecoList .eco-row")].filter(r => !r.hidden).length;
      inp.value = ""; inp.dispatchEvent(new Event("input"));
      return shown;
    })()`);
    check(tag + " ecosystem search filters", search >= 0 && search < d.rows, { shown: search, total: d.rows });
    const dov = await cdp.eval(`(() => { const dr = document.getElementById("nodeDrawer"); return { drawerOverflow: dr.scrollWidth > dr.clientWidth + 1, page: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1 }; })()`);
    check(tag + " drawer no horizontal overflow", !dov.drawerOverflow && !dov.page, dov);
    await cdp.screenshot("growth_drawer_" + tag + ".png");

    // signal badges
    const badges = await cdp.eval(`(() => {
      document.querySelector('.track-tab[data-track="ai-server-packaging"]').click();
      const card = document.querySelector('.node-card[data-node-id="ai-server-oem"]');
      card.click();
      const all = [...document.querySelectorAll("#drawerBody .src-badge")].map(e => e.textContent);
      return { cninfo: all.filter(x => x === "巨潮PDF").length, sec: all.filter(x => x === "SEC").length, rss: all.filter(x => x === "RSS").length };
    })()`);
    await sleep(300);
    check(tag + " node signals show 巨潮PDF/SEC badges", badges.cninfo + badges.sec > 0, badges);

    // growth modal
    await cdp.eval(`document.getElementById("closeDrawerBtn").click()`);
    await sleep(200);
    await cdp.eval(`document.getElementById("openGrowthBtn").click()`);
    await sleep(300);
    const g = await cdp.eval(`(() => {
      const m = document.getElementById("growthModal");
      return { hidden: m.hidden, stats: [...m.querySelectorAll(".growth-stat")].map(e => e.querySelector(".growth-stat-label").textContent + "=" + e.querySelector(".growth-stat-num").textContent), logRows: m.querySelectorAll("#growthLogTable tbody tr").length, pool: m.querySelectorAll(".growth-table").length, text: m.textContent.includes("UTC+8") };
    })()`);
    check(tag + " growth modal opens with stats", !g.hidden && g.stats.length === 8 && g.text, g.stats);
    check(tag + " growth log rows", g.logRows >= 1, g.logRows);
    const gov = await cdp.eval(`(() => { const c = document.querySelector(".growth-modal-card"); const r = c.getBoundingClientRect(); return { cardOverflow: c.scrollWidth > c.clientWidth + 1, withinViewport: r.left >= -1 && r.right <= window.innerWidth + 1, page: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1 }; })()`);
    check(tag + " growth modal no horizontal overflow", !gov.cardOverflow && gov.withinViewport && !gov.page, gov);
    await cdp.screenshot("growth_modal_" + tag + ".png");
    await cdp.eval(`document.getElementById("closeGrowthBtn").click()`);
    await sleep(200);
    const closed = await cdp.eval(`document.getElementById("growthModal").hidden`);
    check(tag + " growth modal closes", closed === true);
  }

  // offline file:// uses bundle
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
  await cdp.send("Page.navigate", { url: "file://" + path.join(ROOT, "index.html") });
  await sleep(900);
  await cdp.eval(`document.getElementById("openGrowthBtn").click()`);
  await sleep(200);
  const off = await cdp.eval(`({ tabs: document.querySelectorAll(".track-tab").length, stats: document.querySelectorAll("#growthModal .growth-stat").length })`);
  check("offline file:// bundle has 8 tabs and growth stats", off.tabs === 8 && off.stats === 8, off);

  check("0 console errors", cdp.consoleErrors.length === 0, cdp.consoleErrors);
  check("0 uncaught exceptions", cdp.exceptions.length === 0, cdp.exceptions);
  console.log(`RESULT ${pass} passed, ${fail} failed`);
  if (fail) process.exitCode = 1;
} finally {
  if (cdp) cdp.close();
  chrome.kill("SIGTERM");
  server.kill("SIGTERM");
}

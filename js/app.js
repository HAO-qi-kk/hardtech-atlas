(() => {
  "use strict";

  const state = {
    manifest: null,
    tracks: {},
    updates: { lastUpdated: "", signals: [] },
    currentTrackId: null,
    view: "topology",
    matrixScope: "track",
    matrixSort: { key: "layer", dir: 1 },
    filters: { domesticStatus: "ALL", techBarrier: "ALL", vcOpportunity: "ALL" },
    filterMode: "highlight",
    expandedNodes: new Set(),
    allExpanded: false,
    activeNode: null,
    updatesOpen: false,
    growthOpen: false,
    ecosystem: null,
    growth: null,
    theme: "light",
  };

  const LAYER_ORDER = { upstream: 1, midstream: 2, downstream: 3 };
  const LAYER_LABEL = { upstream: "上游", midstream: "中游", downstream: "下游" };
  const DOMESTIC_ORDER = { "深度卡脖子": 1, "加速替代中": 2, "基本自主": 3 };
  const BARRIER_ORDER = { "极高": 1, "高": 2, "中": 3 };
  const VC_ORDER = { "黄金切入": 1, "结构性机会": 2, "巨头红海": 3 };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => { el.hidden = true; }, 2400);
  }

  async function loadAtlasData() {
    const isFile = window.location.protocol === "file:";
    if (!isFile) {
      try {
        const mRes = await fetch("data/manifest.json", { cache: "no-store" });
        if (!mRes.ok) throw new Error("manifest fetch failed");
        const manifest = await mRes.json();
        const [trackList, updatesRes] = await Promise.all([
          Promise.all(manifest.tracks.map(async (t) => {
            const r = await fetch(t.file, { cache: "no-store" });
            if (!r.ok) throw new Error("track fetch failed: " + t.file);
            return r.json();
          })),
          fetch("data/updates.json", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
        ]);
        const tracks = {};
        trackList.forEach((tr) => { tracks[tr.id] = tr; });
        state.manifest = manifest;
        state.tracks = tracks;
        state.updates = updatesRes || { lastUpdated: manifest.updatedAt || "", signals: [] };
        const [eco, growth] = await Promise.all([
          fetch("data/ecosystem_companies.json", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
          fetch("data/growth_state.json", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
        ]);
        state.ecosystem = eco || (window.__HARDTECH_ATLAS_BUNDLE__ && window.__HARDTECH_ATLAS_BUNDLE__.ecosystem) || null;
        state.growth = growth || (window.__HARDTECH_ATLAS_BUNDLE__ && window.__HARDTECH_ATLAS_BUNDLE__.growth) || null;
        return;
      } catch (err) {}
    }
    if (window.__HARDTECH_ATLAS_BUNDLE__) {
      const b = window.__HARDTECH_ATLAS_BUNDLE__;
      state.manifest = b.manifest;
      state.tracks = b.tracks;
      state.updates = b.updates || { lastUpdated: b.manifest.updatedAt || "", signals: [] };
      state.ecosystem = b.ecosystem || null;
      state.growth = b.growth || null;
      return;
    }
    throw new Error("无法加载产业链数据，请确认 data/bundle.js 或 data/manifest.json 存在。");
  }


  // ---------- 自主生长：生态扩展上市标的 & 生长状态 ----------
  function decodeEcosystemNode(nodeId) {
    const eco = state.ecosystem;
    if (!eco || !eco.nodes || !eco.nodes[nodeId]) return [];
    const lk = eco.lookups || {};
    const boards = lk.boards || [];
    const labels = lk.boardLabels || {};
    const subsegs = lk.subsegs || [];
    const industries = lk.industries || [];
    const reasons = lk.mapReasons || [];
    return eco.nodes[nodeId].map((row) => ({
      code: row[0], name: row[1], board: boards[row[2]] || "", boardLabel: labels[boards[row[2]]] || boards[row[2]] || "",
      subseg: subsegs[row[3]] || "", industry: industries[row[4]] || "", firstSeen: row[5] || "",
      isNew: !!row[6], mapReason: reasons[row[7]] || "", url: row[8] || "",
    }));
  }

  function curatedLinkFor(nodeId, label) {
    const eco = state.ecosystem;
    if (!eco || !eco.curatedLinks) return null;
    return eco.curatedLinks.find((l) => l.nodeId === nodeId && l.label === label) || null;
  }

  const SIGNAL_TYPE_LABEL = {
    funding: "融资",
    mass_production_or_design_win: "量产/定点",
    tech_breakthrough: "技术突破",
    policy: "政策",
  };

  function signalTypeBadge(s) {
    if (s.legacy || !s.signal_type) {
      return '<span class="sig-type-badge sig-legacy">历史</span>';
    }
    const label = SIGNAL_TYPE_LABEL[s.signal_type] || s.signal_type;
    return '<span class="sig-type-badge sig-' + escapeHtml(s.signal_type) + '">' + escapeHtml(label) + "</span>";
  }

  function sourceCountNote(s) {
    const n = s.source_count || (s.sources && s.sources.length) || 0;
    return n > 1 ? '<span class="src-count">' + n + " 个来源</span>" : "";
  }

  function sourceTypeBadge(s) {
    let st = s.sourceType;
    if (!st) {
      const u = (s.sourceUrl || "").toLowerCase();
      st = u.includes("cninfo.com.cn") ? "巨潮PDF" : (u.includes("sec.gov") || /SEC/.test(s.sourceName || "") ? "SEC" : "RSS");
    }
    const cls = st === "巨潮PDF" ? "src-cninfo" : (st === "SEC" ? "src-sec" : "src-rss");
    return '<span class="src-badge ' + cls + '">' + escapeHtml(st) + '</span>';
  }

  function renderEcosystemSection(node) {
    const list = decodeEcosystemNode(node.id);
    const newCount = list.filter((c) => c.isNew).length;
    const rows = list.map((c) =>
      '<a class="eco-row" href="' + escapeHtml(c.url || "#") + '" target="_blank" rel="noopener noreferrer" data-eco-text="' + escapeHtml((c.name + " " + c.code + " " + c.subseg + " " + c.industry).toLowerCase()) + '">' +
        '<span class="eco-name">' + escapeHtml(c.name) + '</span>' +
        '<span class="eco-code">' + escapeHtml(c.code) + '</span>' +
        '<span class="board-badge">' + escapeHtml(c.boardLabel) + '</span>' +
        '<span class="eco-subseg" title="' + escapeHtml(c.industry) + '">' + escapeHtml(c.subseg) + '</span>' +
        (c.isNew ? '<span class="new-badge">新收录</span>' : '') +
        '<span class="eco-link">巨潮 ↗</span></a>'
    ).join("");
    return '<details class="eco-details" id="ecoDetails"' + (list.length && list.length <= 12 ? " open" : "") + '>' +
      '<summary class="eco-summary"><span>生态扩展上市标的 (' + list.length + ')</span>' +
      (newCount ? '<span class="new-badge">新收录 ' + newCount + '</span>' : '') +
      '<span class="eco-hint">来自通事中国硬科技公司库 · 自动映射</span></summary>' +
      (list.length
        ? '<input type="search" class="eco-search" id="ecoSearch" placeholder="在本节点扩展标的中搜索名称 / 代码 / 细分" aria-label="搜索生态扩展上市标的" />' +
          '<div class="eco-list" id="ecoList">' + rows + '</div><div class="eco-empty" id="ecoEmpty" hidden>没有匹配的扩展标的</div>'
        : '<div class="eco-empty">该节点暂无自动映射的扩展上市标的</div>') +
      '</details>';
  }

  function bindEcosystemSearch() {
    const input = $("ecoSearch");
    if (!input) return;
    input.addEventListener("input", () => {
      const q = input.value.trim().toLowerCase();
      let shown = 0;
      $("ecoList").querySelectorAll(".eco-row").forEach((row) => {
        const ok = !q || row.dataset.ecoText.includes(q);
        row.hidden = !ok;
        if (ok) shown++;
      });
      $("ecoEmpty").hidden = shown !== 0;
    });
    input.addEventListener("click", (e) => e.stopPropagation());
  }

  function renderGrowthModal() {
    const g = state.growth;
    const body = $("growthBody");
    if (!g) {
      body.innerHTML = '<div class="callout-box">暂无自主生长状态数据，等待下一次自动同步生成。</div>';
      return;
    }
    const t = g.totals || {};
    const sig = t.signals || {};
    const cards = [
      ["赛道", t.tracks], ["核心节点", t.nodes], ["精选代表公司", t.curatedCompanies],
      ["生态扩展上市标的", t.ecosystemCompanies], ["巨潮PDF 公告", sig["巨潮PDF"] || 0],
      ["SEC 公告", sig.SEC || 0], ["RSS 动态", sig.RSS || 0], ["未映射观察池", t.unmapped],
    ].map((c) => '<div class="growth-stat"><div class="growth-stat-num">' + escapeHtml(c[1] ?? "-") + '</div><div class="growth-stat-label">' + escapeHtml(c[0]) + '</div></div>').join("");
    const trackRows = Object.keys(g.trackStats || {}).map((tid) => {
      const ts = g.trackStats[tid];
      const tr = state.tracks[tid];
      return '<tr><td>' + escapeHtml((tr ? tr.code + " " : "") + ts.name) + '</td><td>' + ts.nodes + '</td><td>' + ts.curated + '</td><td>' + ts.ecosystem + '</td><td>' + ts.signals + '</td></tr>';
    }).join("");
    const logRows = (g.growth_log || []).map((l) =>
      '<tr><td>' + escapeHtml(l.at) + '</td><td>' + (l.baseline ? "基线建立" : "增量同步") + '</td><td>+' + (l.newCompanies || 0) + '</td><td>+' + (l.newCninfo || 0) + '</td><td>+' + (l.newSec || 0) + '</td><td>' + (l.ecosystemTotal ?? "") + '</td><td>' + (l.signalsTotal ?? "") + '</td></tr>'
    ).join("");
    const pool = (g.unmapped_pool && g.unmapped_pool.groups) || [];
    const poolRows = pool.slice(0, 14).map((p) =>
      '<tr><td>' + escapeHtml(p.subseg || "-") + '</td><td>' + p.count + '</td><td class="pool-samples">' + escapeHtml((p.samples || []).join("、")) + '</td></tr>'
    ).join("");
    body.innerHTML =
      '<p class="growth-meta">最近自动同步：<strong>' + escapeHtml(g.lastSyncAt || "-") + '</strong>（上海时间 UTC+8） · 基线日期 ' + escapeHtml(g.baselineDate || "-") + ' · 中国硬科技公司库 ' + escapeHtml(t.chinaHardtechTotal ?? "-") + ' 家 · 纯 Python 标准库，零模型、零企查查费用</p>' +
      '<div class="growth-stats">' + cards + '</div>' +
      '<h3 class="growth-sec-title">分赛道统计</h3><div class="growth-table-wrap"><table class="growth-table"><thead><tr><th>赛道</th><th>节点</th><th>精选公司</th><th>扩展标的</th><th>动态</th></tr></thead><tbody>' + trackRows + '</tbody></table></div>' +
      '<h3 class="growth-sec-title">自主生长日志（最近 ' + (g.growth_log || []).length + ' 次）</h3><div class="growth-table-wrap"><table class="growth-table" id="growthLogTable"><thead><tr><th>时间 (UTC+8)</th><th>类型</th><th>新收录公司</th><th>新巨潮</th><th>新 SEC</th><th>扩展标的总数</th><th>动态总数</th></tr></thead><tbody>' + logRows + '</tbody></table></div>' +
      '<h3 class="growth-sec-title">未映射观察池（按细分归拢，共 ' + escapeHtml((g.unmapped_pool && g.unmapped_pool.total) || 0) + ' 家）</h3><div class="growth-table-wrap"><table class="growth-table"><thead><tr><th>细分</th><th>数量</th><th>代表公司</th></tr></thead><tbody>' + poolRows + '</tbody></table></div>';
  }

  function openGrowthModal() {
    closeNodeDrawer(false);
    closeUpdatesDrawer(false);
    renderGrowthModal();
    state.growthOpen = true;
    $("growthModal").hidden = false;
    $("backdrop").hidden = false;
  }

  function closeGrowthModal(hideBackdrop = true) {
    state.growthOpen = false;
    const m = $("growthModal");
    if (m) m.hidden = true;
    if (hideBackdrop && !state.updatesOpen && !state.activeNode) $("backdrop").hidden = true;
  }

  function getCurrentTrack() { return state.tracks[state.currentTrackId]; }
  function hasActiveFilters() {
    return state.filters.domesticStatus !== "ALL" || state.filters.techBarrier !== "ALL" || state.filters.vcOpportunity !== "ALL";
  }
  function matchesFilters(node) {
    if (state.filters.domesticStatus !== "ALL" && node.domesticStatus !== state.filters.domesticStatus) return false;
    if (state.filters.techBarrier !== "ALL" && node.techBarrier !== state.filters.techBarrier) return false;
    if (state.filters.vcOpportunity !== "ALL" && node.vcOpportunity !== state.filters.vcOpportunity) return false;
    return true;
  }
  function domesticBadgeClass(val) {
    if (val === "深度卡脖子") return "badge-danger";
    if (val === "加速替代中") return "badge-warn";
    return "badge-ok";
  }
  function vcBadgeClass(val) {
    if (val === "黄金切入") return "badge-vc-gold";
    if (val === "结构性机会") return "badge-vc-struct";
    return "badge-vc-red";
  }
  function getAllNodesFlat() {
    const out = [];
    for (const item of state.manifest.tracks) {
      const tr = state.tracks[item.id];
      if (!tr) continue;
      for (const node of tr.nodes) out.push({ track: tr, node });
    }
    return out;
  }
  function getNodeCompanyList(node) {
    const c = node.companies || {};
    return [...(c.overseas || []), ...(c.domesticListed || []), ...(c.domesticPrivate || [])];
  }
  function formatShortDate(iso) { return iso && iso.length >= 10 ? iso.slice(5) : ""; }

  function applyTheme(theme) {
    state.theme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("hardtech_atlas_theme", theme); } catch {}
  }

  function renderTrackTabs() {
    const container = $("trackTabs");
    container.innerHTML = state.manifest.tracks.map((item) => {
      const tr = state.tracks[item.id];
      const count = tr ? tr.nodes.length : 0;
      const active = item.id === state.currentTrackId ? "active" : "";
      return '<button class="track-tab ' + active + '" data-track="' + escapeHtml(item.id) + '" style="--tab-accent:' + escapeHtml(item.accent) + '">' +
        '<span class="track-tab-dot"></span>' +
        '<span>' + escapeHtml(item.code) + " " + escapeHtml(item.shortName) + '</span>' +
        '<span class="track-tab-count">' + count + '</span></button>';
    }).join("");
    container.querySelectorAll(".track-tab").forEach((btn) => {
      btn.addEventListener("click", () => selectTrack(btn.dataset.track));
    });
  }

  function selectTrack(trackId) {
    if (!state.tracks[trackId]) return;
    state.currentTrackId = trackId;
    const track = getCurrentTrack();
    document.documentElement.style.setProperty("--accent", track.accent || "#2563eb");
    renderTrackTabs();
    renderTrackBanner();
    renderCurrentView();
  }

  function renderTrackBanner() {
    const track = getCurrentTrack();
    $("trackCode").textContent = track.code;
    $("trackTitle").textContent = track.name;
    $("trackOverview").textContent = track.overview;
    $("trackInsight").textContent = track.valueChainInsight;
    const latest = state.updates.lastUpdated || state.manifest.updatedAt || "2026-12-24";
    $("lastUpdatedTag").textContent = "最近更新：" + latest;
  }

  function renderTopology() {
    const track = getCurrentTrack();
    const grid = $("layersGrid");
    const activeFilter = hasActiveFilters();
    let totalMatched = 0;

    const colsHtml = track.layers.map((layer) => {
      const layerNodes = track.nodes.filter((n) => n.layer === layer.id);
      const visibleNodes = layerNodes.filter((n) => {
        const ok = matchesFilters(n);
        if (ok) totalMatched++;
        return state.filterMode === "only" ? ok : true;
      });
      const cardsHtml = visibleNodes.length === 0
        ? '<div class="empty-layer">当前筛选条件下暂无匹配环节</div>'
        : visibleNodes.map((node) => {
            const ok = matchesFilters(node);
            const isExpanded = state.allExpanded || state.expandedNodes.has(node.id);
            const isSelected = state.activeNode && state.activeNode.trackId === track.id && state.activeNode.nodeId === node.id;
            const classes = ["node-card"];
            if (activeFilter && state.filterMode === "highlight") classes.push(ok ? "filter-hot" : "filter-dim");
            if (isSelected) classes.push("selected-card");
            const hasSignals = node.recentSignals && node.recentSignals.length > 0;
            const signalHtml = hasSignals
              ? '<span class="signal-indicator" title="近期有 ' + node.recentSignals.length + ' 条情报更新">' + escapeHtml(formatShortDate(node.recentSignals[0].date)) + ' 新动态</span>'
              : "";
            const subCount = (node.subSegments || []).length;
            const subHtml = isExpanded && subCount > 0
              ? '<div class="node-sub-wrap"><div class="node-sub-list">' + node.subSegments.map((s) => '<span class="sub-chip">' + escapeHtml(s) + '</span>').join("") + '</div></div>'
              : "";
            const crossCount = (node.crossLinks || []).length;
            const compCount = getNodeCompanyList(node).length;
            return '<article class="' + classes.join(" ") + '" data-node-id="' + escapeHtml(node.id) + '" tabindex="0">' +
              '<div class="node-card-top"><h3 class="node-name">' + escapeHtml(node.name) + '</h3>' + signalHtml + '</div>' +
              '<div class="node-en">' + escapeHtml(node.enName || "") + '</div>' +
              '<p class="node-oneliner">' + escapeHtml(node.oneLiner) + '</p>' +
              '<div class="badge-row">' +
                '<span class="badge ' + domesticBadgeClass(node.domesticStatus) + '">' + escapeHtml(node.domesticStatus) + '</span>' +
                '<span class="badge badge-neutral">壁垒·' + escapeHtml(node.techBarrier) + '</span>' +
                '<span class="badge ' + vcBadgeClass(node.vcOpportunity) + '">' + escapeHtml(node.vcOpportunity) + '</span>' +
              '</div>' + subHtml +
              '<div class="node-card-footer">' +
                '<button class="sub-toggle-btn" data-toggle-sub="' + escapeHtml(node.id) + '">' + (isExpanded ? "收起细分" : "展开细分 (" + subCount + ")") + '</button>' +
                '<span class="cross-hint">' + compCount + " 家标杆" + (crossCount > 0 ? " · " + crossCount + " 跨赛道关联" : "") + '</span>' +
              '</div></article>';
          }).join("");
      return '<div class="layer-col" data-layer="' + escapeHtml(layer.id) + '">' +
        '<div class="layer-header"><span class="layer-name">' + escapeHtml(layer.name) + '</span><span class="layer-count">' + visibleNodes.length + '</span></div>' +
        cardsHtml + '</div>';
    }).join("");

    grid.innerHTML = colsHtml;
    $("matchCounter").textContent = "匹配 " + totalMatched + " / " + track.nodes.length;
    $("resetFiltersBtn").hidden = !activeFilter;

    grid.querySelectorAll(".sub-toggle-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const nid = btn.dataset.toggleSub;
        if (state.allExpanded) {
          state.allExpanded = false;
          track.nodes.forEach((n) => state.expandedNodes.add(n.id));
          state.expandedNodes.delete(nid);
          $("toggleExpandAllBtn").textContent = "展开全部细分";
        } else if (state.expandedNodes.has(nid)) {
          state.expandedNodes.delete(nid);
        } else {
          state.expandedNodes.add(nid);
        }
        renderTopology();
      });
    });

    grid.querySelectorAll(".node-card").forEach((card) => {
      const nid = card.dataset.nodeId;
      card.addEventListener("click", () => openNodeDrawer(track.id, nid));
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openNodeDrawer(track.id, nid); }
      });
      card.addEventListener("mouseenter", () => highlightChain(nid));
      card.addEventListener("mouseleave", () => clearChainHighlight());
    });

    requestAnimationFrame(drawDependencyLines);
  }

  function getEdges(track) {
    const edges = [];
    const seen = new Set();
    const nodeIds = new Set(track.nodes.map((n) => n.id));
    for (const node of track.nodes) {
      for (const up of node.upstreamIds || []) {
        if (nodeIds.has(up)) {
          const k = up + "->" + node.id;
          if (!seen.has(k)) { seen.add(k); edges.push({ from: up, to: node.id }); }
        }
      }
      for (const down of node.downstreamIds || []) {
        if (nodeIds.has(down)) {
          const k = node.id + "->" + down;
          if (!seen.has(k)) { seen.add(k); edges.push({ from: node.id, to: down }); }
        }
      }
    }
    return edges;
  }

  function drawDependencyLines() {
    const svg = $("topologySvg");
    const canvas = $("topologyCanvas");
    if (!svg || !canvas || state.view !== "topology") return;
    if (window.innerWidth <= 1120) { svg.innerHTML = ""; return; }
    const track = getCurrentTrack();
    const canvasRect = canvas.getBoundingClientRect();
    svg.setAttribute("viewBox", "0 0 " + canvasRect.width + " " + canvasRect.height);
    const cardRects = new Map();
    canvas.querySelectorAll(".node-card").forEach((el) => {
      const r = el.getBoundingClientRect();
      cardRects.set(el.dataset.nodeId, {
        left: r.left - canvasRect.left,
        right: r.right - canvasRect.left,
        cy: r.top - canvasRect.top + r.height / 2,
      });
    });
    const paths = [];
    for (const e of getEdges(track)) {
      const a = cardRects.get(e.from);
      const b = cardRects.get(e.to);
      if (!a || !b) continue;
      if (b.left <= a.right + 4) continue;
      const dx = Math.max(24, (b.left - a.right) * 0.48);
      const d = "M " + a.right.toFixed(1) + " " + a.cy.toFixed(1) +
        " C " + (a.right + dx).toFixed(1) + " " + a.cy.toFixed(1) +
        ", " + (b.left - dx).toFixed(1) + " " + b.cy.toFixed(1) +
        ", " + b.left.toFixed(1) + " " + b.cy.toFixed(1);
      paths.push('<path class="dep-path" data-from="' + escapeHtml(e.from) + '" data-to="' + escapeHtml(e.to) + '" d="' + d + '" />');
    }
    svg.innerHTML = paths.join("");
  }

  function highlightChain(centerId) {
    const edges = getEdges(getCurrentTrack());
    const upMap = new Map();
    const downMap = new Map();
    edges.forEach((e) => {
      if (!downMap.has(e.from)) downMap.set(e.from, []);
      downMap.get(e.from).push(e.to);
      if (!upMap.has(e.to)) upMap.set(e.to, []);
      upMap.get(e.to).push(e.from);
    });
    const related = new Set([centerId]);
    const walk = (start, map) => {
      const q = [start];
      while (q.length) {
        const cur = q.shift();
        for (const nxt of map.get(cur) || []) {
          if (!related.has(nxt)) { related.add(nxt); q.push(nxt); }
        }
      }
    };
    walk(centerId, upMap);
    walk(centerId, downMap);
    $("layersGrid").querySelectorAll(".node-card").forEach((el) => {
      const id = el.dataset.nodeId;
      el.classList.toggle("chain-active", related.has(id));
      el.classList.toggle("chain-dim", !related.has(id));
    });
    $("topologySvg").querySelectorAll(".dep-path").forEach((p) => {
      const active = related.has(p.dataset.from) && related.has(p.dataset.to);
      p.classList.toggle("active-link", active);
      p.classList.toggle("dim-link", !active);
    });
  }

  function clearChainHighlight() {
    $("layersGrid").querySelectorAll(".node-card").forEach((el) => el.classList.remove("chain-active", "chain-dim"));
    $("topologySvg").querySelectorAll(".dep-path").forEach((p) => p.classList.remove("active-link", "dim-link"));
  }

  function renderMatrix() {
    const rows = state.matrixScope === "all"
      ? getAllNodesFlat()
      : getCurrentTrack().nodes.map((node) => ({ track: getCurrentTrack(), node }));
    const filtered = rows.filter(({ node }) => matchesFilters(node));
    const { key, dir } = state.matrixSort;
    filtered.sort((a, b) => {
      let va, vb;
      if (key === "trackName") { va = a.track.code; vb = b.track.code; }
      else if (key === "layer") { va = LAYER_ORDER[a.node.layer] || 9; vb = LAYER_ORDER[b.node.layer] || 9; }
      else if (key === "domesticStatus") { va = DOMESTIC_ORDER[a.node.domesticStatus] || 9; vb = DOMESTIC_ORDER[b.node.domesticStatus] || 9; }
      else if (key === "techBarrier") { va = BARRIER_ORDER[a.node.techBarrier] || 9; vb = BARRIER_ORDER[b.node.techBarrier] || 9; }
      else if (key === "vcOpportunity") { va = VC_ORDER[a.node.vcOpportunity] || 9; vb = VC_ORDER[b.node.vcOpportunity] || 9; }
      else if (key === "lastUpdated") { va = a.node.lastUpdated || ""; vb = b.node.lastUpdated || ""; }
      else { va = a.node.name; vb = b.node.name; }
      return va < vb ? -dir : va > vb ? dir : 0;
    });
    $("matchCounter").textContent = "匹配 " + filtered.length + " / " + rows.length;
    $("resetFiltersBtn").hidden = !hasActiveFilters();
    const tbody = $("matrixBody");
    if (filtered.length === 0) {
      tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;padding:28px;color:var(--text-muted)">当前筛选条件下暂无匹配节点</td></tr>';
      return;
    }
    tbody.innerHTML = filtered.map(({ track, node }) => {
      const comps = getNodeCompanyList(node).slice(0, 4).join("、");
      const hasSig = node.recentSignals && node.recentSignals.length > 0;
      return '<tr data-track="' + escapeHtml(track.id) + '" data-node="' + escapeHtml(node.id) + '">' +
        '<td><span class="search-track-pill" style="border-left:3px solid ' + escapeHtml(track.accent) + '">' + escapeHtml(track.code) + " " + escapeHtml(track.shortName) + '</span></td>' +
        '<td><div class="matrix-node-title">' + escapeHtml(node.name) + '</div><div class="matrix-node-sub">' + escapeHtml(node.enName || "") + '</div></td>' +
        '<td><span class="badge badge-neutral">' + escapeHtml(LAYER_LABEL[node.layer] || node.layer) + '</span></td>' +
        '<td><span class="badge ' + domesticBadgeClass(node.domesticStatus) + '">' + escapeHtml(node.domesticStatus) + '</span></td>' +
        '<td><span class="badge badge-neutral">' + escapeHtml(node.techBarrier) + '</span></td>' +
        '<td><span class="badge ' + vcBadgeClass(node.vcOpportunity) + '">' + escapeHtml(node.vcOpportunity) + '</span></td>' +
        '<td class="matrix-companies">' + escapeHtml(comps) + '</td>' +
        '<td style="font-family:var(--font-mono);font-size:12px;white-space:nowrap">' + (hasSig ? '<span class="pulse-dot" style="margin-right:5px"></span>' : "") + escapeHtml(node.lastUpdated || "2026-12-24") + '</td></tr>';
    }).join("");
    tbody.querySelectorAll("tr[data-node]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const tid = tr.dataset.track;
        const nid = tr.dataset.node;
        if (tid !== state.currentTrackId) selectTrack(tid);
        openNodeDrawer(tid, nid);
      });
    });
  }

  function renderCurrentView() {
    const isTopo = state.view === "topology";
    $("topologyView").hidden = !isTopo;
    $("matrixView").hidden = isTopo;
    $("toggleExpandAllBtn").hidden = !isTopo;
    document.querySelector(".mode-switch").hidden = !isTopo;
    if (isTopo) renderTopology(); else renderMatrix();
  }

  function openNodeDrawer(trackId, nodeId) {
    const track = state.tracks[trackId];
    if (!track) return;
    const node = track.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    closeUpdatesDrawer(false);
    state.activeNode = { trackId, nodeId };
    $("drawerMetaBadges").innerHTML =
      '<span class="badge" style="background:' + escapeHtml(track.accent) + ';color:#fff">' + escapeHtml(track.code) + " " + escapeHtml(track.shortName) + '</span>' +
      '<span class="badge badge-neutral">' + escapeHtml(LAYER_LABEL[node.layer] || node.layer) + '</span>' +
      '<span class="badge ' + domesticBadgeClass(node.domesticStatus) + '">' + escapeHtml(node.domesticStatus) + '</span>' +
      '<span class="badge badge-neutral">壁垒·' + escapeHtml(node.techBarrier) + '</span>' +
      '<span class="badge ' + vcBadgeClass(node.vcOpportunity) + '">' + escapeHtml(node.vcOpportunity) + '</span>';
    $("drawerTitle").textContent = node.name;
    $("drawerEnTitle").textContent = (node.enName || "") + " · 最近核验更新：" + (node.lastUpdated || "2026-12-24");

    const routesHtml = (node.techRoutes || []).map((r) =>
      '<tr><td style="font-weight:600;min-width:120px">' + escapeHtml(r.name) + '</td>' +
      '<td>' + escapeHtml(r.principle) + '</td>' +
      '<td>' + escapeHtml(r.advantage) + '</td>' +
      '<td>' + escapeHtml(r.bottleneck) + '</td>' +
      '<td style="white-space:nowrap"><span class="badge badge-neutral">' + escapeHtml(r.maturity) + '</span></td></tr>'
    ).join("");

    const c = node.companies || {};
    const renderCompTags = (arr) => (arr || []).length
      ? arr.map((x) => '<span class="company-tag">' + escapeHtml(x) + '</span>').join("")
      : '<span style="font-size:12px;color:var(--text-muted)">暂无公开代表</span>';
    const renderListedTags = (arr) => (arr || []).length
      ? arr.map((x) => {
          const link = curatedLinkFor(node.id, x);
          if (!link) return '<span class="company-tag">' + escapeHtml(x) + '</span>';
          const bl = ((state.ecosystem && state.ecosystem.lookups && state.ecosystem.lookups.boardLabels) || {})[link.board] || "";
          return '<a class="company-tag company-tag-linked" href="' + escapeHtml(link.url) + '" target="_blank" rel="noopener noreferrer" title="巨潮资讯披露页">' +
            escapeHtml(x) + '<span class="company-code">' + escapeHtml(link.code) + (bl ? " · " + escapeHtml(bl) : "") + '</span></a>';
        }).join("")
      : '<span style="font-size:12px;color:var(--text-muted)">暂无公开代表</span>';

    const vc = node.vcThesis || { keyMetrics: [], redFlags: [], focusAngle: "" };
    const crossLinksHtml = (node.crossLinks || []).length
      ? '<div class="cross-links-wrap">' + node.crossLinks.map((cl) => {
          const tt = state.tracks[cl.trackId];
          const tn = tt && tt.nodes.find((x) => x.id === cl.nodeId);
          if (!tt || !tn) return "";
          return '<button class="cross-link-btn" data-jump-track="' + escapeHtml(cl.trackId) + '" data-jump-node="' + escapeHtml(cl.nodeId) + '">' +
            '<div class="cross-link-top"><span>↗ ' + escapeHtml(tt.code) + " " + escapeHtml(tt.shortName) + " · " + escapeHtml(tn.name) + '</span><span style="font-size:11px;color:var(--text-muted)">点击跳转</span></div>' +
            '<div class="cross-link-reason">' + escapeHtml(cl.reason) + '</div></button>';
        }).join("") + '</div>'
      : '<div style="font-size:12.5px;color:var(--text-muted)">暂无跨赛道直接跳转节点</div>';

    const signalsHtml = node.recentSignals && node.recentSignals.length > 0
      ? node.recentSignals.map((s) =>
          '<div class="signal-card">' +
            '<div class="signal-meta"><span class="signal-date">' + escapeHtml(s.date) + '</span>' + sourceTypeBadge(s) + signalTypeBadge(s) + sourceCountNote(s) + '<span class="badge badge-ok">' + escapeHtml(s.type) + '</span><span>' + escapeHtml(s.contributor || "通事情报源") + '</span></div>' +
            '<div class="signal-title">' + escapeHtml(s.title) + '</div>' +
            '<p class="signal-summary">' + escapeHtml(s.summary) + '</p>' +
            (s.impact ? '<div class="signal-impact"><strong>产业链影响：</strong>' + escapeHtml(s.impact) + '</div>' : "") +
            '<div class="signal-foot"><span>来源：' + escapeHtml(s.sourceName) + '</span>' +
            (s.sourceUrl ? '<a href="' + escapeHtml(s.sourceUrl) + '" target="_blank" rel="noopener noreferrer">查看原始公开出处 ↗</a>' : "") +
            '</div></div>'
        ).join("")
      : '<div class="callout-box" style="font-size:12.5px;color:var(--text-muted)">该节点基线已核验至 ' + escapeHtml(node.lastUpdated || "2026-12-24") + '。支持通过 <code>inbox/*.json</code> + <code>scripts/ingest_update.py</code> 自动追加最新情报。</div>';

    $("drawerBody").innerHTML =
      '<section class="detail-section"><h3 class="detail-sec-title"><span class="sec-num">01</span> 一句话定位与细分覆盖</h3>' +
        '<div class="callout-box">' + escapeHtml(node.oneLiner) + '</div>' +
        '<div class="node-sub-list">' + (node.subSegments || []).map((s) => '<span class="sub-chip">' + escapeHtml(s) + '</span>').join("") + '</div></section>' +
      '<section class="detail-section"><h3 class="detail-sec-title"><span class="sec-num">02</span> 核心工艺与物理瓶颈</h3>' +
        '<div class="callout-box callout-physics">' + escapeHtml(node.physicsBottleneck) + '</div></section>' +
      '<section class="detail-section"><h3 class="detail-sec-title"><span class="sec-num">03</span> 主流与前沿技术路线对比</h3>' +
        '<div class="route-table-wrap"><table class="route-table"><thead><tr><th>技术路线</th><th>核心原理 / 工艺</th><th>主要优势</th><th>量产瓶颈</th><th>成熟度</th></tr></thead><tbody>' + routesHtml + '</tbody></table></div></section>' +
      '<section class="detail-section"><h3 class="detail-sec-title"><span class="sec-num">04</span> 国内外代表公司格局（公开信息）</h3>' +
        '<div class="companies-grid">' +
          '<div class="company-col"><div class="company-col-title">海外龙头</div><div class="company-tags">' + renderCompTags(c.overseas) + '</div></div>' +
          '<div class="company-col"><div class="company-col-title">国内上市 / 成熟龙头</div><div class="company-tags">' + renderListedTags(c.domesticListed) + '</div></div>' +
          '<div class="company-col"><div class="company-col-title">国内一级市场 / 新锐</div><div class="company-tags">' + renderCompTags(c.domesticPrivate) + '</div></div>' +
        '</div>' + renderEcosystemSection(node) + '</section>' +
      '<section class="detail-section"><h3 class="detail-sec-title"><span class="sec-num">05</span> 国产替代现状与卡脖子点</h3>' +
        '<div class="callout-box">' + escapeHtml(node.localizationDetail) + '</div></section>' +
      '<section class="detail-section"><h3 class="detail-sec-title"><span class="sec-num">06</span> 早期硬科技 VC 投资判断要点</h3>' +
        '<div class="vc-grid">' +
          '<div class="vc-card"><div class="vc-card-title good">✓ 关键尽调验证指标</div><ul class="vc-list">' + (vc.keyMetrics || []).map((m) => "<li>" + escapeHtml(m) + "</li>").join("") + '</ul></div>' +
          '<div class="vc-card"><div class="vc-card-title bad">✕ 常见踩坑与伪需求红旗</div><ul class="vc-list">' + (vc.redFlags || []).map((f) => "<li>" + escapeHtml(f) + "</li>").join("") + '</ul></div>' +
        '</div>' +
        '<div class="vc-angle-box"><strong>切入视角：</strong>' + escapeHtml(vc.focusAngle) + '</div>' +
        '<div style="margin-top:4px"><div style="font-size:12px;font-weight:700;color:var(--text-muted);margin-bottom:6px">跨赛道关联节点</div>' + crossLinksHtml + '</div></section>' +
      '<section class="detail-section"><h3 class="detail-sec-title"><span class="sec-num">07</span> 近期动态与来源追踪</h3>' + signalsHtml + '</section>';

    $("drawerBody").scrollTop = 0;
    bindEcosystemSearch();
    $("drawerBody").querySelectorAll(".cross-link-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectTrack(btn.dataset.jumpTrack);
        openNodeDrawer(btn.dataset.jumpTrack, btn.dataset.jumpNode);
      });
    });
    $("backdrop").hidden = false;
    $("nodeDrawer").classList.add("open");
    $("nodeDrawer").setAttribute("aria-hidden", "false");
    $("layersGrid").querySelectorAll(".node-card").forEach((el) => {
      el.classList.toggle("selected-card", el.dataset.nodeId === nodeId && trackId === state.currentTrackId);
    });
  }

  function closeNodeDrawer(hideBackdrop = true) {
    if (state.growthOpen) { state.growthOpen = false; const gm = $("growthModal"); if (gm) gm.hidden = true; }
    state.activeNode = null;
    $("nodeDrawer").classList.remove("open");
    $("nodeDrawer").setAttribute("aria-hidden", "true");
    if (hideBackdrop && !state.updatesOpen) $("backdrop").hidden = true;
    $("layersGrid").querySelectorAll(".node-card").forEach((el) => el.classList.remove("selected-card"));
  }

  function stepNode(delta) {
    if (!state.activeNode) return;
    const track = state.tracks[state.activeNode.trackId];
    if (!track) return;
    const ordered = [...track.nodes].sort((a, b) => (LAYER_ORDER[a.layer] || 9) - (LAYER_ORDER[b.layer] || 9));
    const idx = ordered.findIndex((n) => n.id === state.activeNode.nodeId);
    if (idx < 0) return;
    const next = ordered[(idx + delta + ordered.length) % ordered.length];
    openNodeDrawer(track.id, next.id);
  }

  function populateFeedTrackFilter() {
    const sel = $("feedTrackFilter");
    sel.innerHTML = '<option value="ALL">全部赛道 (' + state.updates.signals.length + ')</option>' +
      state.manifest.tracks.map((t) => {
        const cnt = state.updates.signals.filter((s) => s.trackId === t.id).length;
        return '<option value="' + escapeHtml(t.id) + '">' + escapeHtml(t.code) + " " + escapeHtml(t.shortName) + " (" + cnt + ")</option>";
      }).join("");
  }

  function renderUpdatesFeed() {
    const tid = $("feedTrackFilter").value;
    const type = $("feedTypeFilter").value;
    const sigTypeEl = $("feedSignalTypeFilter");
    const sigType = sigTypeEl ? sigTypeEl.value : "ALL";
    const list = (state.updates.signals || []).filter((s) => {
      if (tid !== "ALL" && s.trackId !== tid) return false;
      if (type !== "ALL" && s.type !== type) return false;
      if (sigType === "legacy") {
        if (!(s.legacy || !s.signal_type)) return false;
      } else if (sigType !== "ALL" && s.signal_type !== sigType) {
        return false;
      }
      return true;
    });
    const body = $("updatesBody");
    if (list.length === 0) {
      body.innerHTML = '<div class="empty-layer">当前筛选条件下暂无情报动态</div>';
      return;
    }
    body.innerHTML = list.map((s) => {
      const tr = state.tracks[s.trackId];
      const nd = tr && tr.nodes.find((n) => n.id === s.nodeId);
      return '<article class="signal-card clickable" data-jump-track="' + escapeHtml(s.trackId) + '" data-jump-node="' + escapeHtml(s.nodeId) + '">' +
        '<div class="signal-meta"><span class="signal-date">' + escapeHtml(s.date) + '</span>' + sourceTypeBadge(s) + signalTypeBadge(s) + sourceCountNote(s) + '<span class="badge badge-ok">' + escapeHtml(s.type) + '</span>' +
        (tr ? '<span class="search-track-pill" style="border-left:3px solid ' + escapeHtml(tr.accent) + '">' + escapeHtml(tr.code) + " " + escapeHtml(tr.shortName) + '</span>' : "") + '</div>' +
        '<div class="signal-title">' + escapeHtml(s.title) + '</div>' +
        '<p class="signal-summary">' + escapeHtml(s.summary) + '</p>' +
        (s.impact ? '<div class="signal-impact"><strong>产业链影响：</strong>' + escapeHtml(s.impact) + '</div>' : "") +
        '<div class="signal-foot"><span>定位节点：<strong>' + escapeHtml(nd ? nd.name : s.nodeId) + '</strong></span><span>' + escapeHtml(s.sourceName) + '</span></div></article>';
    }).join("");
    body.querySelectorAll(".signal-card.clickable").forEach((el) => {
      el.addEventListener("click", () => {
        const jTrack = el.dataset.jumpTrack;
        const jNode = el.dataset.jumpNode;
        closeUpdatesDrawer(false);
        selectTrack(jTrack);
        openNodeDrawer(jTrack, jNode);
      });
    });
  }

  function openUpdatesDrawer() {
    closeNodeDrawer(false);
    state.updatesOpen = true;
    renderUpdatesFeed();
    $("backdrop").hidden = false;
    $("updatesDrawer").classList.add("open");
    $("updatesDrawer").setAttribute("aria-hidden", "false");
  }

  function closeUpdatesDrawer(hideBackdrop = true) {
    state.updatesOpen = false;
    $("updatesDrawer").classList.remove("open");
    $("updatesDrawer").setAttribute("aria-hidden", "true");
    if (hideBackdrop && !state.activeNode) $("backdrop").hidden = true;
  }

  function highlightMatch(text, query) {
    const safe = escapeHtml(text);
    const q = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return safe.replace(new RegExp("(" + q + ")", "gi"), "<mark>$1</mark>");
  }

  function runGlobalSearch(rawQuery) {
    const q = rawQuery.trim();
    const dropdown = $("searchDropdown");
    $("searchClear").hidden = !q;
    if (!q) { dropdown.hidden = true; dropdown.innerHTML = ""; return; }
    const ql = q.toLowerCase();
    const hits = [];
    for (const { track, node } of getAllNodesFlat()) {
      const fields = [
        { label: "节点", text: node.name, weight: 10 },
        { label: "英文", text: node.enName || "", weight: 8 },
        { label: "细分", text: (node.subSegments || []).join(" / "), weight: 7 },
        { label: "公司", text: getNodeCompanyList(node).join(" / "), weight: 7 },
        { label: "定位", text: node.oneLiner || "", weight: 5 },
        { label: "工艺瓶颈", text: node.physicsBottleneck || "", weight: 4 },
        { label: "国产替代", text: node.localizationDetail || "", weight: 4 },
        { label: "技术路线", text: (node.techRoutes || []).map((r) => r.name + " " + r.principle).join(" / "), weight: 4 },
      ];
      let best = null, score = 0;
      for (const f of fields) {
        const idx = f.text.toLowerCase().indexOf(ql);
        if (idx >= 0) {
          score += f.weight;
          if (!best) {
            const start = Math.max(0, idx - 22);
            const snippet = (start > 0 ? "…" : "") + f.text.slice(start, idx + q.length + 46) + (idx + q.length + 46 < f.text.length ? "…" : "");
            best = f.label + "：" + snippet;
          }
        }
      }
      if (score > 0) hits.push({ track, node, score, snippet: best });
    }
    hits.sort((a, b) => b.score - a.score);
    const top = hits.slice(0, 14);
    if (top.length === 0) {
      dropdown.innerHTML = '<div class="search-empty">未找到与「' + escapeHtml(q) + '」相关的产业链节点或公司</div>';
    } else {
      dropdown.innerHTML = top.map((h) =>
        '<button class="search-result-item" data-track="' + escapeHtml(h.track.id) + '" data-node="' + escapeHtml(h.node.id) + '">' +
          '<div class="search-result-head"><span class="search-track-pill" style="border-left:3px solid ' + escapeHtml(h.track.accent) + '">' + escapeHtml(h.track.code) + " " + escapeHtml(h.track.shortName) + '</span>' +
          '<span class="search-node-name">' + highlightMatch(h.node.name, q) + '</span>' +
          '<span class="badge ' + domesticBadgeClass(h.node.domesticStatus) + '" style="margin-left:auto">' + escapeHtml(h.node.domesticStatus) + '</span></div>' +
          '<div class="search-snippet">' + highlightMatch(h.snippet, q) + '</div></button>'
      ).join("");
      dropdown.querySelectorAll(".search-result-item").forEach((btn) => {
        btn.addEventListener("click", () => {
          dropdown.hidden = true;
          selectTrack(btn.dataset.track);
          openNodeDrawer(btn.dataset.track, btn.dataset.node);
        });
      });
    }
    dropdown.hidden = false;
  }

  function nodeToMarkdown(track, node) {
    const c = node.companies || {};
    const vc = node.vcThesis || {};
    const out = [
      "## " + node.name + "（" + (node.enName || "") + "）",
      "- **赛道 / 层级**：" + track.name + " · " + (LAYER_LABEL[node.layer] || node.layer),
      "- **三维评级**：国产替代「" + node.domesticStatus + "」 | 技术壁垒「" + node.techBarrier + "」 | 早期 VC 机会「" + node.vcOpportunity + "」",
      "- **一句话定位**：" + node.oneLiner,
      "- **核心工艺与物理瓶颈**：" + node.physicsBottleneck,
      "- **主流技术路线**：",
      ...(node.techRoutes || []).map((r) => "  - **" + r.name + "**（" + r.maturity + "）：" + r.principle + "；优势：" + r.advantage + "；瓶颈：" + r.bottleneck),
      "- **代表公司**：海外（" + (c.overseas || []).join("、") + "）；国内上市/成熟（" + (c.domesticListed || []).join("、") + "）；国内一级/新锐（" + (c.domesticPrivate || []).join("、") + "）",
      "- **国产替代现状**：" + node.localizationDetail,
      "- **早期 VC 尽调指标**：" + (vc.keyMetrics || []).join("；"),
      "- **常见红旗**：" + (vc.redFlags || []).join("；"),
      "- **切入视角**：" + (vc.focusAngle || ""),
    ];
    if (node.recentSignals && node.recentSignals.length > 0) {
      out.push("- **近期情报动态**：");
      node.recentSignals.forEach((s) => out.push("  - [" + s.date + "] " + s.title + "（" + s.sourceName + (s.sourceUrl ? " " + s.sourceUrl : "") + "）"));
    }
    return out.join("\n");
  }

  function downloadFile(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function getExportScopeRows() {
    const all = state.view === "matrix" && state.matrixScope === "all";
    const rows = all ? getAllNodesFlat() : getCurrentTrack().nodes.map((node) => ({ track: getCurrentTrack(), node }));
    return rows.filter(({ node }) => matchesFilters(node));
  }

  function bindEvents() {
    [$("viewTopologyBtn"), $("viewMatrixBtn")].forEach((btn) => {
      btn.addEventListener("click", () => {
        state.view = btn.dataset.view;
        $("viewTopologyBtn").classList.toggle("active", state.view === "topology");
        $("viewMatrixBtn").classList.toggle("active", state.view === "matrix");
        $("viewTopologyBtn").setAttribute("aria-selected", String(state.view === "topology"));
        $("viewMatrixBtn").setAttribute("aria-selected", String(state.view === "matrix"));
        renderCurrentView();
      });
    });
    [$("matrixScopeTrack"), $("matrixScopeAll")].forEach((btn) => {
      btn.addEventListener("click", () => {
        state.matrixScope = btn.dataset.scope;
        $("matrixScopeTrack").classList.toggle("active", state.matrixScope === "track");
        $("matrixScopeAll").classList.toggle("active", state.matrixScope === "all");
        renderMatrix();
      });
    });
    document.querySelectorAll(".matrix-table th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const k = th.dataset.sort;
        if (state.matrixSort.key === k) state.matrixSort.dir *= -1;
        else state.matrixSort = { key: k, dir: 1 };
        renderMatrix();
      });
    });
    document.querySelectorAll(".chip-row").forEach((row) => {
      const fk = row.dataset.filter;
      row.querySelectorAll(".chip").forEach((chip) => {
        chip.addEventListener("click", () => {
          state.filters[fk] = chip.dataset.value;
          row.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c === chip));
          renderCurrentView();
        });
      });
    });
    [$("modeHighlightBtn"), $("modeFilterBtn")].forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filterMode = btn.dataset.mode;
        $("modeHighlightBtn").classList.toggle("active", state.filterMode === "highlight");
        $("modeFilterBtn").classList.toggle("active", state.filterMode === "only");
        renderCurrentView();
      });
    });
    $("toggleExpandAllBtn").addEventListener("click", () => {
      state.allExpanded = !state.allExpanded;
      if (!state.allExpanded) state.expandedNodes.clear();
      $("toggleExpandAllBtn").textContent = state.allExpanded ? "收起全部细分" : "展开全部细分";
      if (state.view === "topology") renderTopology();
    });
    $("resetFiltersBtn").addEventListener("click", () => {
      state.filters = { domesticStatus: "ALL", techBarrier: "ALL", vcOpportunity: "ALL" };
      document.querySelectorAll(".chip-row").forEach((row) => {
        row.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c.dataset.value === "ALL"));
      });
      renderCurrentView();
    });
    const searchInput = $("globalSearch");
    searchInput.addEventListener("input", () => runGlobalSearch(searchInput.value));
    searchInput.addEventListener("focus", () => { if (searchInput.value.trim()) runGlobalSearch(searchInput.value); });
    $("searchClear").addEventListener("click", () => { searchInput.value = ""; runGlobalSearch(""); searchInput.focus(); });
    document.addEventListener("click", (e) => {
      if (!$("searchWrap").contains(e.target)) $("searchDropdown").hidden = true;
      if (!$("exportMenuWrap").contains(e.target)) { $("exportDropdown").hidden = true; $("exportToggleBtn").setAttribute("aria-expanded", "false"); }
    });
    $("exportToggleBtn").addEventListener("click", () => {
      const open = $("exportDropdown").hidden;
      $("exportDropdown").hidden = !open;
      $("exportToggleBtn").setAttribute("aria-expanded", String(open));
    });
    $("exportMdBtn").addEventListener("click", () => {
      $("exportDropdown").hidden = true;
      const rows = getExportScopeRows();
      const header = "# HardTech Atlas 硬科技产业链导出简报\n\n> 导出时间：" + new Date().toISOString().slice(0, 10) + " | 匹配节点：" + rows.length + " 个 | Author: Astor\n\n---\n\n";
      const body = rows.map(({ track, node }) => nodeToMarkdown(track, node)).join("\n\n---\n\n");
      downloadFile("hardtech-atlas-" + state.currentTrackId + ".md", header + body + "\n", "text/markdown;charset=utf-8");
      showToast("已导出 " + rows.length + " 个节点为 Markdown");
    });
    $("exportJsonBtn").addEventListener("click", () => {
      $("exportDropdown").hidden = true;
      const rows = getExportScopeRows();
      const payload = { exportedAt: new Date().toISOString(), author: "Astor", filters: state.filters, count: rows.length, nodes: rows.map(({ track, node }) => ({ trackId: track.id, trackName: track.name, ...node })) };
      downloadFile("hardtech-atlas-" + state.currentTrackId + ".json", JSON.stringify(payload, null, 2), "application/json;charset=utf-8");
      showToast("已导出 " + rows.length + " 个节点为 JSON");
    });
    $("closeDrawerBtn").addEventListener("click", () => closeNodeDrawer());
    $("prevNodeBtn").addEventListener("click", () => stepNode(-1));
    $("nextNodeBtn").addEventListener("click", () => stepNode(1));
    $("copyNodeMdBtn").addEventListener("click", async () => {
      if (!state.activeNode) return;
      const tr = state.tracks[state.activeNode.trackId];
      const nd = tr && tr.nodes.find((n) => n.id === state.activeNode.nodeId);
      if (!nd) return;
      const md = nodeToMarkdown(tr, nd);
      try { await navigator.clipboard.writeText(md); showToast("已复制节点 Markdown 简报"); }
      catch { downloadFile(nd.id + ".md", md + "\n", "text/markdown;charset=utf-8"); showToast("已下载节点 Markdown 简报"); }
    });
    $("openUpdatesBtn").addEventListener("click", openUpdatesDrawer);
    $("closeUpdatesBtn").addEventListener("click", () => closeUpdatesDrawer());
    $("feedTrackFilter").addEventListener("change", renderUpdatesFeed);
    $("feedTypeFilter").addEventListener("change", renderUpdatesFeed);
    if ($("feedSignalTypeFilter")) $("feedSignalTypeFilter").addEventListener("change", renderUpdatesFeed);
    $("backdrop").addEventListener("click", () => { closeNodeDrawer(false); closeUpdatesDrawer(false); closeGrowthModal(false); $("backdrop").hidden = true; });
    $("themeToggleBtn").addEventListener("click", () => applyTheme(state.theme === "light" ? "dark" : "light"));
    document.addEventListener("keydown", (e) => {
      const tag = document.activeElement && document.activeElement.tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if (e.key === "/" && !typing) { e.preventDefault(); $("globalSearch").focus(); }
      else if (e.key === "Escape") { $("searchDropdown").hidden = true; $("exportDropdown").hidden = true; closeNodeDrawer(false); closeUpdatesDrawer(false); closeGrowthModal(false); $("backdrop").hidden = true; }
      else if (state.activeNode && !typing) {
        if (e.key === "ArrowUp") { e.preventDefault(); stepNode(-1); }
        else if (e.key === "ArrowDown") { e.preventDefault(); stepNode(1); }
      }
    });
    window.addEventListener("resize", () => { if (state.view === "topology") requestAnimationFrame(drawDependencyLines); });
  }

  function bindGrowthControls() {
    const btn = $("openGrowthBtn");
    if (btn) btn.addEventListener("click", openGrowthModal);
    const close = $("closeGrowthBtn");
    if (close) close.addEventListener("click", () => closeGrowthModal(true));
  }

  async function init() {
    try { const s = localStorage.getItem("hardtech_atlas_theme"); if (s === "dark" || s === "light") applyTheme(s); } catch {}
    try { await loadAtlasData(); } catch (err) {
      $("trackTitle").textContent = "数据加载失败";
      $("trackOverview").textContent = err.message;
      return;
    }
    const totalNodes = getAllNodesFlat().length;
    const sigCount = (state.updates.signals || []).length;
    $("updatesCountBadge").textContent = String(sigCount);
    $("footerStats").textContent = state.manifest.tracks.length + " 大赛道 · " + totalNodes + " 个核心节点 · " + sigCount + " 条公开核验动态 · 支持离线与自动生长";
    populateFeedTrackFilter();
    bindEvents();
    bindGrowthControls();
    selectTrack(state.manifest.tracks[0].id);
  }

  document.addEventListener("DOMContentLoaded", init);
})();

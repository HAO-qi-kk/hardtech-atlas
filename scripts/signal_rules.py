#!/usr/bin/env python3
"""
HardTech Atlas 四类硬信号准入规则（纯 Python 标准库，零 LLM）。

新信号必须同时满足：
  (a) 关键词 / 公告类型规则将其归入恰好一类：
      funding | mass_production_or_design_win | tech_breakthrough | policy
      无法归类、或多类并列且无明确胜出者 → 拒绝
  (b) 能通过 node_keywords.json 映射到具体图谱节点或代表公司；无匹配 → 拒绝
  (c) 具备原始出处 URL 与可解析发布日期；缺任一 → 拒绝
  (d) 金额、数量等数字只允许从标题/摘要原文照录，禁止推算或补全
  (e) 48 小时内多家独立来源报道同一事件 → 合并为一条，写入 sources 与 source_count

历史条目不删除：能被规则明确分类的回填 signal_type；其余标记 legacy: true。
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
from typing import Any
from urllib.parse import urlparse

SIGNAL_TYPES = (
    "funding",
    "mass_production_or_design_win",
    "tech_breakthrough",
    "policy",
)

SIGNAL_TYPE_LABELS = {
    "funding": "融资",
    "mass_production_or_design_win": "量产/定点",
    "tech_breakthrough": "技术突破",
    "policy": "政策",
}

# 旧版中文 type 字段：保持 UI / 入库协议兼容
SIGNAL_TYPE_TO_LEGACY_TYPE = {
    "funding": "代表公司动态",
    "mass_production_or_design_win": "量产进展",
    "tech_breakthrough": "技术突破",
    "policy": "代表公司动态",
}

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
URL_RE = re.compile(r"^https?://", re.I)

# 标题分 2、摘要分 1；胜出类须严格高于第二名，且得分至少为 2（标题命中或摘要多词），否则拒绝。
# 英文泛词（chips / raises / record / yield / benchmark）必须带语境，避免误伤消费电子与论文摘要。
TYPE_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    "funding": [
        re.compile(p, re.I)
        for p in (
            r"融资",
            r"定增",
            r"定向增发",
            r"非公开发行",
            r"向特定对象发行",
            r"募集配套资金",
            r"募资",
            r"\bIPO\b",
            r"首次公开发行",
            r"挂牌上市",
            r"\bSeries\s*[A-F]\b",
            r"\bSeries\s+(?:Seed|Angel)\b",
            r"\braises?\s+\$",
            r"\braised\s+\$",
            r"\braises?\s+(?:funding|capital|million|billion)",
            r"\braised\s+(?:funding|capital|million|billion)",
            r"\bfunding round\b",
            r"\bfundraises?\b",
            r"\bseed funding\b",
            r"战略投资",
            r"领投",
            r"跟投",
            r"增发融资",
            r"非注册股份",
            r"股权融资",
            r"完成.{0,8}轮",
            r"[A-F]轮融资",
            r"天使轮",
            r"Pre-?[A-F]\+?轮",
        )
    ],
    "mass_production_or_design_win": [
        re.compile(p, re.I)
        for p in (
            r"量产",
            r"定点",
            r"中标",
            r"订单",
            r"出货",
            r"批量交付",
            r"批量出货",
            r"投产",
            r"产能爬坡",
            r"装车",
            r"\bshipments?\b",
            r"\bdesign[\s-]?wins?\b",
            r"\bmass production\b",
            r"\bvolume production\b",
            r"\bstarts? production\b",
            r"won (?:a |the )?(?:bid|tender|contract|order)",
        )
    ],
    "tech_breakthrough": [
        re.compile(p, re.I)
        for p in (
            r"突破",
            r"首发",
            r"流片",
            r"良率",
            r"首次成功",
            r"新纪录",
            r"创.{0,3}纪录",
            r"\bbreakthrough\b",
            r"\btape-?outs?\b",
            r"\b(?:wafer |process )?yield\b",
            r"\b(?:sets?|set|new|world)\s+benchmarks?\b",
            r"\bbenchmark record\b",
            r"\bworld record\b",
            r"\bnew record\b",
            r"\brecord (?:yield|efficiency|density|performance)\b",
            r"\bfirst[- ]ever\b",
        )
    ],
    "policy": [
        re.compile(p, re.I)
        for p in (
            r"政策",
            r"工信部",
            r"发改委",
            r"国务院",
            r"通知",
            r"规划",
            r"征求意见",
            r"实施方案",
            r"出口管制",
            r"实体清单",
            r"新管制",
            r"管制预期",
            r"管制法案",
            r"芯片管制",
            r"制裁",
            r"\bexport controls?\b",
            r"\bsanctions?\b",
            r"\bentity list\b",
        )
    ]
    + [
        re.compile(r"\bCHIPS(?:\s+and\s+Science)?\s+Act\b"),
        re.compile(r"\bCHIPS Act\b"),
        re.compile(r"(?<![A-Za-z])CHIPS(?![A-Za-z])"),
    ],
}

# 公告类型（巨潮 event_type / SEC 可读类型）→ 信号类型
ANNOUNCEMENT_TYPE_MAP = {
    "定增": "funding",
    "非公开发行": "funding",
    "配股": "funding",
    "IPO": "funding",
    "融资": "funding",
    "增发融资": "funding",
    "增发融资/非注册股份发行": "funding",
    "中标": "mass_production_or_design_win",
    "重大合同": "mass_production_or_design_win",
    "日常经营合同": "mass_production_or_design_win",
}

PROMO_RE = re.compile(
    r"\b(?:best|hot|top|daily)\s+deals?\b|"
    r"\bdeals?\s+(?:of the day|under\s+\$)|"
    r"\b(?:discount|coupon|giveaway)\b|"
    r"\bon sale\b|"
    r"优惠|促销|折扣|好价|降价|补贴价|开箱|评测",
    re.I,
)
MA_DEAL_RE = re.compile(
    r"\b(?:acquisition|merger|takeover|buyout)\b|"
    r"\bM\s*&\s*A\b|"
    r"\bdeal\s+to\s+(?:acquire|buy|purchase|merge)\b|"
    r"收购|并购|购买资产|发行股份购买",
    re.I,
)

# 从文本中抽出“看起来像数量/金额”的片段，用于照录校验
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?\s*(?:%|％|亿|万|千|美元|元|台|片|吨|GWh|MWh|kWh|nm|μm|um)?"
    r")(?![A-Za-z0-9])",
    re.I,
)

STOP_TOKENS = {
    "the", "and", "for", "says", "said", "will", "with", "that", "this", "from",
    "are", "has", "have", "its", "how", "why", "what", "new", "into", "after",
    "over", "about", "more", "than", "their", "they", "was", "but", "not",
    "公司", "公告", "关于", "股份", "有限", "产品", "市场", "发布",
}


def parse_publish_date(value: Any) -> str | None:
    """解析发布日期，成功则返回 YYYY-MM-DD，否则 None。"""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    m = DATE_RE.match(s)
    if m:
        try:
            dt.date.fromisoformat(m.group(1))
            return m.group(1)
        except ValueError:
            return None
    for fmt in ("%Y/%m/%d", "%Y.%m.%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return dt.datetime.strptime(s[:32], fmt).date().isoformat()
        except ValueError:
            continue
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d.date().isoformat()
    except ValueError:
        return None


def is_original_url(url: Any) -> bool:
    s = str(url or "").strip()
    if not URL_RE.match(s):
        return False
    try:
        p = urlparse(s)
    except Exception:
        return False
    return bool(p.netloc)


def is_promo_not_ma(title: str, summary: str = "") -> bool:
    """促销 deal 拒绝；并购语境下的 deal 不按促销处理。"""
    text = f"{title or ''} {summary or ''}"
    if MA_DEAL_RE.search(text):
        return False
    if PROMO_RE.search(title or ""):
        return True
    if re.search(r"\bdeals?\b", title or "", re.I) and not MA_DEAL_RE.search(text):
        return True
    return False


def _score_type(patterns: list[re.Pattern[str]], title: str, summary: str) -> int:
    score = 0
    for pat in patterns:
        if pat.search(title or ""):
            score += 2
        elif pat.search(summary or ""):
            score += 1
    return score


def classify_signal_type(
    title: str,
    summary: str = "",
    event_type: str | None = None,
) -> tuple[str | None, str]:
    """
    返回 (signal_type 或 None, 原因)。
    原因：ok / unclassified / ambiguous / promo
    """
    title = title or ""
    summary = summary or ""
    if is_promo_not_ma(title, summary):
        return None, "promo"

    scores = {t: _score_type(TYPE_PATTERNS[t], title, summary) for t in SIGNAL_TYPES}
    mapped = ANNOUNCEMENT_TYPE_MAP.get((event_type or "").strip())
    if mapped:
        scores[mapped] = scores.get(mapped, 0) + 3

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    best_type, best_score = ranked[0]
    second_score = ranked[1][1]
    if best_score < 2:
        return None, "unclassified"
    if best_score == second_score:
        return None, "ambiguous"
    return best_type, "ok"


def extract_numbers(text: str) -> list[str]:
    return [m.group(1).replace(" ", "") for m in NUMBER_RE.finditer(text or "")]


def numbers_are_verbatim(source_text: str, stored_text: str) -> bool:
    """stored_text 中出现的数量/金额必须能在 source_text 中找到原文。"""
    source_norm = re.sub(r"\s+", "", source_text or "")
    for num in extract_numbers(stored_text or ""):
        token = num.replace(" ", "")
        if token and token not in source_norm and token not in (source_text or ""):
            # 允许千分位差异：去掉逗号再比一次
            compact_src = source_norm.replace(",", "")
            if token.replace(",", "") not in compact_src:
                return False
    return True


def load_keyword_index(kw_data: dict) -> dict:
    nodes = {}
    companies = []
    for n in kw_data.get("nodes") or []:
        nid = n.get("nodeId")
        if not nid:
            continue
        nodes[nid] = n
        for c in n.get("companies") or []:
            name = str(c).strip()
            if len(name) >= 2:
                companies.append((name, nid, n.get("trackId")))
    companies.sort(key=lambda x: -len(x[0]))
    return {"nodes": nodes, "companies": companies, "raw": kw_data}


def _name_in_text(name: str, text: str) -> bool:
    n = (name or "").strip()
    blob = text or ""
    if len(n) < 2 or not blob:
        return False
    if re.search(r"[A-Za-z0-9]", n):
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", blob, re.I) is not None
    return n in blob


def match_node_or_company(
    index: dict,
    title: str = "",
    summary: str = "",
    node_id: str | None = None,
    track_id: str | None = None,
    company: str | None = None,
) -> dict | None:
    """映射到具体节点或代表公司。已给出的合法 nodeId 视为匹配成功。"""
    nodes = index.get("nodes") or {}
    if node_id and node_id in nodes:
        n = nodes[node_id]
        if track_id and n.get("trackId") and track_id != n.get("trackId"):
            return None
        return {
            "trackId": n.get("trackId"),
            "nodeId": node_id,
            "company": company or "",
            "match": "node",
        }

    blob = f"{title or ''} {summary or ''} {company or ''}"
    if company:
        for name, nid, tid in index.get("companies") or []:
            if name.lower() == company.lower() or _name_in_text(name, company) or _name_in_text(company, name):
                return {"trackId": tid, "nodeId": nid, "company": name, "match": "company"}

    for name, nid, tid in index.get("companies") or []:
        if _name_in_text(name, blob):
            return {"trackId": tid, "nodeId": nid, "company": name, "match": "company"}

    # 节点名 / 关键词（较长词优先，避免短词误伤）
    candidates = []
    for nid, n in nodes.items():
        terms = [n.get("name") or "", n.get("enName") or ""] + list(n.get("keywords") or [])
        for term in terms:
            t = str(term).strip()
            if len(t) < 2:
                continue
            candidates.append((len(t), t, nid, n.get("trackId")))
    candidates.sort(reverse=True)
    for _ln, term, nid, tid in candidates:
        if re.search(r"[A-Za-z0-9]", term):
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", blob, re.I):
                return {"trackId": tid, "nodeId": nid, "company": "", "match": "keyword"}
        elif term in blob:
            return {"trackId": tid, "nodeId": nid, "company": "", "match": "keyword"}
    return None


def admit_new_signal(
    item: dict,
    index: dict,
    source_title: str | None = None,
    source_summary: str | None = None,
) -> dict:
    """
    对新信号做准入判定。
    返回 {"ok": bool, "reason": str, "signal_type": str|None, "date": str|None, "match": dict|None}
    """
    title = (item.get("title") or "").strip()
    summary = (item.get("summary") or "").strip()
    url = (item.get("sourceUrl") or item.get("url") or "").strip()
    date = parse_publish_date(item.get("date") or item.get("published") or item.get("published_at"))
    if not is_original_url(url):
        return {"ok": False, "reason": "missing_url", "signal_type": None, "date": date, "match": None}
    if not date:
        return {"ok": False, "reason": "missing_date", "signal_type": None, "date": None, "match": None}

    match = match_node_or_company(
        index,
        title=title,
        summary=summary,
        node_id=item.get("nodeId"),
        track_id=item.get("trackId"),
        company=item.get("company"),
    )
    if not match:
        return {"ok": False, "reason": "missing_node", "signal_type": None, "date": date, "match": None}

    sig_type, why = classify_signal_type(title, summary, item.get("event_type") or item.get("announcement_type"))
    if not sig_type:
        return {"ok": False, "reason": why, "signal_type": None, "date": date, "match": match}

    src_title = source_title if source_title is not None else title
    src_summary = source_summary if source_summary is not None else summary
    source_blob = f"{src_title} {src_summary}"
    stored_blob = f"{title} {summary}"
    if not numbers_are_verbatim(source_blob, stored_blob):
        return {"ok": False, "reason": "inferred_numbers", "signal_type": sig_type, "date": date, "match": match}

    return {"ok": True, "reason": "ok", "signal_type": sig_type, "date": date, "match": match}


def classify_existing_signal(item: dict, index: dict) -> dict:
    """
    历史条目：能明确分类且仍满足 URL/日期/节点 → 回填 signal_type；
    否则标记 legacy，不删除。
    """
    title = (item.get("title") or "").strip()
    summary = (item.get("summary") or "").strip()
    url = (item.get("sourceUrl") or "").strip()
    date = parse_publish_date(item.get("date"))
    match = match_node_or_company(
        index,
        title=title,
        summary=summary,
        node_id=item.get("nodeId"),
        track_id=item.get("trackId"),
    )
    sig_type, why = classify_signal_type(title, summary, item.get("event_type"))
    confident = bool(sig_type) and bool(date) and is_original_url(url) and bool(match)
    return {
        "confident": confident,
        "signal_type": sig_type if confident else (sig_type or None),
        "legacy": not confident,
        "reason": "ok" if confident else (why if not sig_type else ("missing_url" if not is_original_url(url) else ("missing_date" if not date else "missing_node"))),
        "date": date,
        "match": match,
    }


def _norm_title(t: str) -> str:
    return re.sub(r"[\W_]+", "", (t or "").lower())


def _tokens(text: str) -> set[str]:
    t = (text or "").lower()
    out = set(re.findall(r"[a-z][a-z0-9\-]{2,}|\d+(?:\.\d+)?%?", t))
    for seg in re.findall(r"[\u4e00-\u9fff]+", t):
        out |= {seg[k : k + 2] for k in range(len(seg) - 1)}
    return {x for x in out if x not in STOP_TOKENS}


def _days_apart(a: str, b: str) -> int:
    try:
        return abs((dt.date.fromisoformat(a[:10]) - dt.date.fromisoformat(b[:10])).days)
    except Exception:
        return 999


def _host(url: str) -> str:
    try:
        host = urlparse(url or "").netloc.lower()
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def same_event_within_48h(a: dict, b: dict) -> bool:
    """同一节点、日期相差不超过 2 天（覆盖 48 小时窗口）、标题相近或共享特征词。"""
    if (a.get("nodeId") or "") != (b.get("nodeId") or ""):
        return False
    if _days_apart(a.get("date") or "", b.get("date") or "") > 2:
        return False
    ta, tb = _norm_title(a.get("title") or ""), _norm_title(b.get("title") or "")
    if ta and tb:
        if ta == tb:
            return True
        if min(len(ta), len(tb)) >= 8 and difflib.SequenceMatcher(None, ta, tb).ratio() >= 0.72:
            return True
        short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
        if len(short) >= 12 and short in long_:
            return True
    A = _tokens(f"{a.get('title') or ''} {a.get('summary') or ''}")
    B = _tokens(f"{b.get('title') or ''} {b.get('summary') or ''}")
    if not A or not B:
        return False
    shared = A & B
    if len(shared) / min(len(A), len(B)) < 0.34:
        return False
    return True


def independent_outlet(a: dict, b: dict) -> bool:
    ua, ub = (a.get("sourceUrl") or "").strip(), (b.get("sourceUrl") or "").strip()
    if ua and ub and ua.rstrip("/").lower() == ub.rstrip("/").lower():
        return False
    ha, hb = _host(ua), _host(ub)
    if ha and hb and ha != hb:
        return True
    na, nb = (a.get("sourceName") or "").strip(), (b.get("sourceName") or "").strip()
    return bool(na and nb and na != nb)


def source_record(item: dict) -> dict:
    return {
        "date": item.get("date") or "",
        "name": item.get("sourceName") or "",
        "url": item.get("sourceUrl") or "",
    }


def ensure_sources(entry: dict) -> dict:
    sources = list(entry.get("sources") or [])
    primary = source_record(entry)
    urls = {(s.get("url") or "").rstrip("/").lower() for s in sources}
    if primary["url"] and primary["url"].rstrip("/").lower() not in urls:
        sources.insert(0, primary)
    # 去重并稳定排序
    seen = set()
    uniq = []
    for s in sources:
        key = ((s.get("url") or "").rstrip("/").lower(), s.get("name") or "")
        if key in seen:
            continue
        seen.add(key)
        uniq.append({"date": s.get("date") or "", "name": s.get("name") or "", "url": s.get("url") or ""})
    uniq.sort(key=lambda s: (s.get("date") or "", s.get("name") or "", s.get("url") or ""))
    entry["sources"] = uniq
    entry["source_count"] = len(uniq)
    return entry


def merge_into_existing(existing: dict, incoming: dict) -> dict:
    """把独立来源合并进已有条目。"""
    ensure_sources(existing)
    incoming_src = source_record(incoming)
    urls = {(s.get("url") or "").rstrip("/").lower() for s in existing["sources"]}
    if incoming_src["url"] and incoming_src["url"].rstrip("/").lower() not in urls:
        existing["sources"].append(incoming_src)
    existing["sources"].sort(key=lambda s: (s.get("date") or "", s.get("name") or "", s.get("url") or ""))
    existing["source_count"] = len(existing["sources"])
    # 保留较早日期作为事件日
    if incoming.get("date") and existing.get("date") and incoming["date"] < existing["date"]:
        existing["date"] = incoming["date"]
    return existing


def find_merge_target(incoming: dict, existing_signals: list[dict]) -> dict | None:
    for ex in existing_signals:
        if same_event_within_48h(incoming, ex) and independent_outlet(incoming, ex):
            return ex
        # 已合并过的 sources 里若出现同一 URL，视为重复而非新来源
        for src in ex.get("sources") or []:
            if (src.get("url") or "").rstrip("/").lower() == (incoming.get("sourceUrl") or "").rstrip("/").lower():
                return ex
    return None

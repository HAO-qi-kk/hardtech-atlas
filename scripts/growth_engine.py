#!/usr/bin/env python3
"""
HardTech Atlas 自主生长引擎（纯 Python 标准库，零 LLM、零企查查费用）

1. 读取通事资讯站 china_hardtech.json（2,829 家中国上市硬科技公司），按
   产业链图谱原始标注 atlas → 精选代表公司 → 赛道/行业/细分/名称关键词规则
   确定性映射到 8 条赛道的节点，生成 data/ecosystem_companies.json。
2. 把巨潮 PDF 公告（macro_calendar.cninfo_filings.items）与美股 SEC 公告
   （macro_calendar.sec_filings）按公司 → 节点映射追加进 data/updates.json 与节点 recentSignals。
3. 维护 data/growth_state.json：每家公司 firstSeen、isNew（14 天内新收录）、
   最近 30 次自主生长日志与分赛道/分节点统计、未映射观察池。
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
import signal_rules as sr  # noqa: E402

SHANGHAI = ZoneInfo("Asia/Shanghai")
NEW_DAYS = 14
LOG_KEEP = 30
BOARD_LABEL = {"star": "科创板", "chinext": "创业板", "main": "主板", "bse": "北交所", "hk": "港股"}


def shanghai_now() -> dt.datetime:
    return dt.datetime.now(SHANGHAI)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, obj, compact: bool = False) -> None:
    if compact:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(obj, ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")


def norm_name(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"^(\*ST|ST|XD|N|C)", "", s) if re.match(r"^(\*ST|ST)", s) else s
    s = re.sub(r"[-－](W|B|S|SW|P|U|UW)$", "", s)
    return s.replace(" ", "").lower()


def curated_variants(raw: str) -> list[str]:
    """'日发精机（磨床）' / '力量钻石 / 沃尔德（培育/功能金刚石）' -> candidate names."""
    text = (raw or "").strip()
    out = []
    for part in re.split(r"\s*/\s*", text):
        base = re.sub(r"[（(].*?[）)]", "", part).strip()
        if base:
            out.append(base)
        m = re.search(r"[（(]([^）)]+)[）)]", part)
        if m:
            out.append(m.group(1).strip())
    return out


# ---------------------------------------------------------------------------
# 节点映射规则（确定性：按顺序匹配，先命中先归属）
# 每条规则: (nodeId, [名称关键词], [行业/细分关键词])
# ---------------------------------------------------------------------------
NAME_RULES: dict[str, list[tuple[str, list[str], list[str]]]] = {
    "aerospace-commercial": [
        ("aero-superalloy", ["钢研高纳", "图南股份", "西部超导", "航宇科技", "航材股份", "中航重机", "三角防务"], []),
        ("aero-composites", ["光威复材", "中简科技", "中复神鹰", "中航高科", "佳力奇", "光启技术", "广联航空", "华秦科技"], ["其他纤维"]),
        ("aero-engine", ["航发动力", "航发控制", "航发科技", "航亚科技", "应流股份"], []),
        ("aero-rocket", ["中天火箭", "航天动力", "火箭"], []),
        ("aero-drone", ["无人机", "纵横股份", "航天彩虹"], []),
        ("aero-remote-sensing", ["星图测控", "中科星图"], []),
        ("aero-satcom", ["卫通", "北斗", "导航", "思壮", "海格通信", "华力创通", "振芯", "星网宇达", "航图"], ["卫星应用"]),
        ("aero-lowalt", ["航新科技", "海特高新", "威海广泰", "莱斯信息"], []),
        ("aero-avionics", ["机载", "智明达", "晨曦航空", "航天电器", "新兴装备", "安达维尔", "恒宇信通", "天奥电子", "新光光电", "航天智装", "理工导航"], []),
        ("aero-satellite", ["中国卫星", "航天环宇", "卫星", "航天电子", "雷科防务"], []),
        ("aero-airframe", ["中航西飞", "中航沈飞", "中航成飞", "洪都航空", "中直股份", "爱乐达", "迈信林", "北摩高科", "炼石航空", "江航装备", "超卓航科", "立航科技", "晟楠科技", "国科军工"], []),
    ],
    "medtech-biotech": [
        ("med-ai-pharma", ["晶泰", "剂泰"], []),
        ("med-surgical-robot", ["机器人", "天智航", "精锋", "真健康"], []),
        ("med-genomics", ["华大智造", "华大基因", "贝瑞基因", "诺禾致源"], []),
        ("med-clinical-hospital", ["卫宁健康", "创业慧康", "嘉和美康", "麦迪科技", "艾隆科技", "和仁科技", "万达信息", "思创医惠"], ["医疗服务"]),
        ("med-cxo", ["药明康德", "康龙化成", "凯莱英", "泰格医药", "美迪西", "药明生物", "药明合联", "博腾", "睿智医药", "阳光诺和", "百诚医药", "万邦医药", "益诺思", "泓博医药", "诚达药业", "金凯生科", "药石科技"], []),
        ("med-imaging", ["联影", "万东医疗", "奕瑞", "祥生医疗", "开立医疗", "健信超导", "澳华内镜", "东软集团", "超研股份", "海泰新光", "辰光医疗", "迈瑞医疗"], []),
        ("med-ivd", ["新产业", "安图生物", "迈克生物", "万孚", "圣湘", "艾德生物", "凯普生物", "达安基因", "热景", "安旭", "东方生物", "仁度", "英诺特", "之江生物", "硕世", "赛科希德", "科美诊断", "亚辉龙", "普门科技", "安必平", "奥泰生物", "浩欧博", "博拓生物", "利德曼", "博晖", "迪瑞", "九强生物", "美康生物", "透景", "基蛋", "万泰生物", "丹娜生物", "科华生物", "明德生物", "博晖创新", "爱威科技", "MIRXES"], []),
        ("med-biomaterials", ["华熙", "昊海", "爱美客", "冠昊", "正海生物", "锦波", "山东药玻", "正川", "华兰股份", "百瑞吉", "奥精医疗", "佰仁医疗", "迈普医学", "康拓医疗"], []),
        ("med-reagents", ["诺唯赞", "义翘神州", "百普赛斯", "近岸蛋白", "奥浦迈", "药康生物", "百奥赛图", "洁特生物", "毕得医药", "康为世纪"], []),
        ("med-implantables", ["乐普", "心脉医疗", "惠泰", "微电生理", "威高骨科", "春立", "大博医疗", "爱博医疗", "沛嘉", "启明医疗", "三友医疗", "赛诺医疗", "南微医学", "健帆", "微创", "心玮", "先瑞达", "健世", "百心安", "堃博", "归创", "爱得科技", "康沣", "北芯生命", "三鑫医疗", "康德莱"], []),
    ],
    "industrial-software-eda": [
        ("sw-eda-ip", ["华大九天", "概伦", "广立微", "芯原股份", "灿芯"], ["EDA"]),
        ("sw-database", ["达梦", "星环", "海量数据", "太极股份"], []),
        ("sw-os", ["中国软件", "麒麟信安", "中科创达", "诚迈", "卓易信息", "宝兰德", "普元", "中创股份"], ["基础软件/操作系统", "基础软件"]),
        ("sw-cad-cae", ["中望", "浩辰", "索辰", "品茗", "盈建科", "霍莱沃"], []),
        ("sw-cybersecurity", ["奇安信", "深信服", "安恒", "山石网科", "绿盟", "启明星辰", "三六零", "格尔软件", "永信至诚", "盛邦安全", "安博通", "迪普科技", "任子行", "中孚信息", "数字认证", "国投智能", "信安", "网安", "电科网安"], []),
        ("sw-ai-foundation", ["科大讯飞", "商汤", "智谱", "MINIMAX", "云从", "虹软", "出门问问", "云知声", "明略", "创新奇智", "拓尔思"], []),
        ("sw-industrial-control", ["中控技术", "宝信软件", "柏楚", "鼎捷", "赛意", "天玛智控", "科达自控", "北路智控", "金橙子", "雷赛"], []),
        ("sw-smart-factory", ["能科科技", "井松智能", "今天国际", "龙软科技", "航天软件"], []),
        ("sw-enterprise-apps", ["金山办公", "用友", "金蝶", "福昕", "致远互联", "泛微", "万兴科技", "合合信息", "彩讯"], []),
    ],
}

# 行业/细分兜底（仅在名称规则未命中时使用）
FALLBACK_RULES: dict[str, list[tuple[str, str, str]]] = {
    # sector -> list of (field value substring, field, nodeId)
    "aerospace-commercial": [
        ("航空装备", "subseg", "aero-airframe"),
    ],
    "medtech-biotech": [
        ("生物医药", "industry", "med-biopharma"),
        ("创新药", "subseg", "med-biopharma"),
        ("药品及生物科技", "industry", "med-biopharma"),
    ],
    "industrial-software-eda": [
        ("行业应用软件", "industry", "sw-enterprise-apps"),
        ("软件服务", "industry", "sw-enterprise-apps"),
        ("其他软件服务", "industry", "sw-enterprise-apps"),
    ],
}

RULE_SECTORS = {
    "aerospace-commercial": {"aero", "other", "energy_mat", "robotics", "semi", "ai_optical", "software"},
    "medtech-biotech": {"medtech", "other", "software"},
    "industrial-software-eda": {"software", "other", "ai_optical", "aero", "semi"},
}
# 名称关键词只在这些赛道内生效的例外：医疗机器人必须属于医疗赛道
NAME_RULE_SECTOR_ONLY = {"med-surgical-robot": {"medtech"}, "med-clinical-hospital": {"medtech", "software", "other"}}

# 原 5 条赛道：按通事公司库的细分标签做保守映射（只映射语义明确的细分）
OLD_SUBSEG_NODE = {
    "工业机器人本体": "emb-humanoid",
    "工业/人形机器人本体": "emb-humanoid",
    "服务/特种机器人": "emb-humanoid",
    "PCB/覆铜板": "ai-pcb-ccl",
}
OLD_NAME_RULES = [
    ("emb-reducer", ["减速器", "威力传动", "奕帆传动"]),
    ("emb-screw", ["丝杠", "五洲新春", "贝斯特"]),
    ("emb-motor", ["鸣志", "步科", "江苏雷利", "微特电机"]),
    ("lco-optical-module", ["光模块", "德科立", "联特科技", "长芯博创"]),
    ("lco-dc-system", ["数据港", "奥飞数据", "光环新网", "润泽科技", "首都在线"]),
    ("ai-pcb-ccl", ["电路", "沪电", "深南电路", "生益"]),
    ("ssm-cathode", ["当升", "容百", "德方纳米", "湖南裕能", "万润新能", "龙蟠科技", "丰元股份"]),
    ("ssm-anode", ["璞泰来", "尚太科技", "中科电气", "杉杉"]),
    ("semi-fab-line", ["中芯国际", "华虹", "晶合集成", "芯联集成", "粤芯半导体"]),
]

SECTOR_TRACK = {
    "aero": "aerospace-commercial",
    "medtech": "medtech-biotech",
    "software": "industrial-software-eda",
}

# 航空航天赛道中的轨交、船舶、地面防务不属于「商业航天与航空装备」，不挂入节点
AERO_EXCLUDE_SUBSEG = {"轨道交通装备", "船舶与海洋装备", "地面防务装备"}


def build_node_lookup(atlas: Path):
    manifest = load_json(atlas / "data" / "manifest.json")
    tracks = {}
    for item in manifest["tracks"]:
        tracks[item["id"]] = load_json(atlas / item["file"])
    node_track = {}
    name_to_node = {}
    for tid, tr in tracks.items():
        for n in tr["nodes"]:
            node_track[n["id"]] = tid
            name_to_node[n["name"]] = n["id"]
    return manifest, tracks, node_track, name_to_node


def curated_index(tracks: dict) -> dict[str, list[tuple[str, str, str]]]:
    """normalized company name -> [(trackId, nodeId, raw display)] for domesticListed curated entries."""
    idx: dict[str, list[tuple[str, str, str]]] = {}
    for tid, tr in tracks.items():
        for n in tr["nodes"]:
            for raw in (n.get("companies") or {}).get("domesticListed", []) or []:
                for v in curated_variants(raw):
                    idx.setdefault(norm_name(v), []).append((tid, n["id"], raw))
    return idx


def match_curated(company_name: str, idx: dict) -> list[tuple[str, str, str]]:
    key = norm_name(company_name)
    if key in idx:
        return idx[key]
    return []


def subseg_node(c: dict, name_to_node: dict) -> str | None:
    sub = (c.get("subseg") or "").strip()
    if len(sub) < 3 or sub in {"医疗器械", "半导体"}:
        return None
    for name, nid in name_to_node.items():
        if name == sub or name.startswith(sub):
            return nid
    return None


def rule_map(c: dict, node_ids: set[str]) -> tuple[str | None, str]:
    sector = c.get("sector", "")
    name = c.get("name", "")
    subseg = c.get("subseg", "")
    industry = c.get("industry", "")
    # 名称规则：先看本赛道，再看跨赛道（如 other 赛道里的高温合金、碳纤维）
    order = []
    if sector in SECTOR_TRACK:
        order.append(SECTOR_TRACK[sector])
    order += [t for t in NAME_RULES if t not in order]
    if sector == "aero" and subseg in AERO_EXCLUDE_SUBSEG:
        return None, "非商业航天/航空（轨交、船舶或地面防务）"
    for tid in order:
        if sector not in RULE_SECTORS.get(tid, set()):
            continue
        for nid, nkws, ikws in NAME_RULES[tid]:
            if nid not in node_ids:
                continue
            only = NAME_RULE_SECTOR_ONLY.get(nid)
            if only is not None and sector not in only:
                continue
            if any(k.lower() in name.lower() for k in nkws):
                return nid, "名称关键词"
            if tid == SECTOR_TRACK.get(sector) and any(k in industry or k in subseg for k in ikws):
                return nid, "行业关键词"
    tid = SECTOR_TRACK.get(sector)
    if tid:
        for val, field, nid in FALLBACK_RULES.get(tid, []):
            if nid in node_ids and val in (c.get(field) or ""):
                return nid, "行业/细分兜底"
    return None, "未匹配到节点"


def map_companies(atlas: Path, china: dict):
    manifest, tracks, node_track, name_to_node = build_node_lookup(atlas)
    node_ids = set(node_track)
    cidx = curated_index(tracks)
    companies = china.get("companies", [])
    curated_links: dict[str, dict] = {}   # raw curated display -> listing info
    eco: dict[str, list[dict]] = {nid: [] for nid in node_track}
    unmapped: list[dict] = []
    curated_codes: set[str] = set()
    for c in companies:
        hits = match_curated(c.get("name", ""), cidx)
        if hits:
            curated_codes.add(c["code"])
            for tid, nid, raw in hits:
                curated_links.setdefault(f"{nid}|{raw}", {
                    "trackId": tid, "nodeId": nid, "label": raw, "code": c["code"],
                    "board": c.get("board", ""), "url": c.get("url", ""),
                })
    for c in companies:
        if c["code"] in curated_codes:
            continue
        if any(g_norm == norm_name(c.get("name", "")) for g_norm in []):
            continue
        nid = None
        reason = ""
        atlas_name = (c.get("atlas") or "").strip()
        if atlas_name and atlas_name in name_to_node:
            nid, reason = name_to_node[atlas_name], "产业链图谱原始标注"
        else:
            nid = subseg_node(c, name_to_node)
            reason = "细分环节对应图谱节点"
            if not nid and c.get("sector") in {"semi", "ai_optical", "robotics", "energy_mat"}:
                nid = OLD_SUBSEG_NODE.get(c.get("subseg", ""))
                reason = "细分标签映射"
                if not nid:
                    for cand_nid, kws in OLD_NAME_RULES:
                        if any(k in c.get("name", "") for k in kws):
                            nid, reason = cand_nid, "名称关键词"
                            break
            if not nid:
                nid, reason = rule_map(c, node_ids)
            if nid and nid not in node_ids:
                nid = None
        if nid:
            eco[nid].append({
                "code": c["code"], "name": c["name"], "board": c.get("board", ""),
                "subseg": c.get("subseg", ""), "industry": c.get("industry", ""),
                "url": c.get("url", ""), "sector": c.get("sector", ""), "layer": c.get("layer", ""),
                "mapReason": reason,
            })
        else:
            unmapped.append({
                "code": c["code"], "name": c["name"], "board": c.get("board", ""),
                "sector": c.get("sector", ""), "subseg": c.get("subseg", ""),
                "industry": c.get("industry", ""), "reason": reason,
            })
    for nid in eco:
        eco[nid].sort(key=lambda x: (x["board"] != "star", x["code"]))
    return manifest, tracks, node_track, eco, curated_links, unmapped


# ---------------------------------------------------------------------------
# 公告 → 节点
# ---------------------------------------------------------------------------
CNINFO_SKIP_EVENTS = {"分红", "回购"}
SEC_SKIP_EVENTS = {"债券融资"}
SEC_NOISE_RE = re.compile(r"票据发行|债券发行|notes offering|senior notes|股东诉讼|股利|monthend", re.I)

SEC_TICKER_NODE = {
    "NVDA": "ai-gpu-asic", "AMD": "ai-gpu-asic", "AVGO": "ai-switch-chip", "MRVL": "ai-switch-chip",
    "TSM": "ai-cowos", "INTC": "semi-fab-line",
    "ASML": "semi-lithography", "AMAT": "semi-deposition", "LRCX": "semi-etch", "KLAC": "semi-metrology",
    "SNPS": "sw-eda-ip", "CDNS": "sw-eda-ip", "ARM": "sw-eda-ip",
    "MU": "ai-hbm",
    "QCOM": "ai-gpu-asic", "TXN": "ai-power-vrm", "ADI": "ai-power-vrm", "ON": "ssm-sic-gan",
    "WOLF": "ssm-sic-gan", "NXPI": "emb-brain-vla", "MCHP": "emb-brain-vla",
    "VRT": "lco-cdu", "ANET": "ai-switch-chip", "COHR": "lco-optical-chip", "LITE": "lco-optical-chip",
    "SMCI": "ai-server-oem", "DELL": "ai-server-oem",
    "AMZN": "lco-dc-system", "ORCL": "sw-database", "MSFT": "sw-ai-foundation", "GOOGL": "sw-ai-foundation",
    "META": "sw-ai-foundation", "PLTR": "sw-ai-foundation", "AAPL": "sw-os",
    "TSLA": "emb-humanoid",
}


def company_node_index(eco: dict, curated_links: dict, china: dict) -> dict[str, str]:
    """code -> nodeId（生态映射优先，其次精选代表公司所在节点）。"""
    idx: dict[str, str] = {}
    for nid, lst in eco.items():
        for c in lst:
            idx[c["code"]] = nid
    for link in curated_links.values():
        idx.setdefault(link["code"], link["nodeId"])
    return idx


def norm_url(url: str) -> str:
    return (url or "").strip().split("#")[0].rstrip("/").lower()


def signal_source_type(sig: dict) -> str:
    st = sig.get("sourceType")
    if st:
        return st
    url = (sig.get("sourceUrl") or "").lower()
    src = sig.get("sourceName") or ""
    if "cninfo.com.cn" in url:
        return "巨潮PDF"
    if "sec.gov" in url or "SEC" in src:
        return "SEC"
    return "RSS"


def filing_signals(feeds: dict, code_node: dict, node_track: dict, tracks: dict) -> list[dict]:
    mc = feeds.get("macro_calendar") if isinstance(feeds, dict) else None
    if not isinstance(mc, dict):
        return []
    node_name = {n["id"]: n["name"] for tr in tracks.values() for n in tr["nodes"]}
    out = []
    cn = mc.get("cninfo_filings") or {}
    for it in (cn.get("items") or []) if isinstance(cn, dict) else []:
        if not isinstance(it, dict):
            continue
        nid = code_node.get(str(it.get("code", "")))
        url = (it.get("url") or "").strip()
        date = it.get("date") or ""
        if not nid or not url.startswith("http") or not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
            continue
        ev = it.get("event_type") or "公告"
        if ev in CNINFO_SKIP_EVENTS:
            continue
        title = f"{it.get('name', '')}：{it.get('title', '')}".strip("：")
        out.append({
            "date": date, "trackId": node_track[nid], "nodeId": nid,
            "type": "代表公司动态",
            "title": title[:140],
            "summary": f"{it.get('name', '')}（{it.get('code', '')}）于 {date} 在巨潮资讯披露公告，类型：{ev}。",
            "sourceName": "巨潮资讯 CNINFO",
            "sourceUrl": url,
            "sourceType": "巨潮PDF",
            "event_type": ev,
            "impact": f"自动关联至「{node_name[nid]}」节点，供产业链跟踪参考；事实以公告原文为准。",
            "contributor": "通事情报源（零消耗自动映射）",
        })
    for fl in mc.get("sec_filings") or []:
        if not isinstance(fl, dict):
            continue
        ticker = (fl.get("ticker") or "").upper()
        nid = SEC_TICKER_NODE.get(ticker)
        url = (fl.get("url") or "").strip()
        date = fl.get("filing_date") or ""
        if not nid or nid not in node_track or not url.startswith("http") or not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
            continue
        ev = fl.get("event_type") or ""
        title = (fl.get("title") or fl.get("description") or "").strip()
        if ev in SEC_SKIP_EVENTS or SEC_NOISE_RE.search(title) or SEC_NOISE_RE.search(url):
            continue
        company = fl.get("company") or ticker
        form = (fl.get("form") or "").upper()
        out.append({
            "date": date, "trackId": node_track[nid], "nodeId": nid,
            "type": "代表公司动态",
            "title": f"{company}（{ticker}）：{title}"[:140],
            "summary": f"{company} 于 {date} 向美国 SEC 提交 {form} 文件" + (f"，类型：{ev}" if ev else "") + "。",
            "sourceName": "SEC EDGAR",
            "sourceUrl": url,
            "sourceType": "SEC",
            "event_type": ev,
            "impact": f"自动关联至「{node_name[nid]}」节点，供产业链跟踪参考；事实以原文为准。",
            "contributor": "通事情报源（零消耗自动映射）",
        })
    return out


def merge_filing_signals(atlas: Path, tracks: dict, manifest: dict, sigs: list[dict]) -> dict:
    updates_path = atlas / "data" / "updates.json"
    updates = load_json(updates_path)
    kw_path = atlas / "data" / "node_keywords.json"
    kw_index = sr.load_keyword_index(load_json(kw_path)) if kw_path.exists() else {"nodes": {}, "companies": []}
    existing_urls = {norm_url(s.get("sourceUrl", "")) for s in updates.get("signals", [])}
    existing_ids = {s.get("id") for s in updates.get("signals", [])}
    added = {"巨潮PDF": 0, "SEC": 0}
    dirty_tracks = set()
    for s in sorted(sigs, key=lambda x: (x["date"], x["sourceUrl"])):
        key = norm_url(s["sourceUrl"])
        if key in existing_urls:
            continue
        admit = sr.admit_new_signal(s, kw_index)
        if not admit["ok"]:
            continue
        merge_target = sr.find_merge_target(s, updates.get("signals", []))
        if merge_target is not None:
            sr.merge_into_existing(merge_target, s)
            node = next(n for n in tracks[s["trackId"]]["nodes"] if n["id"] == s["nodeId"])
            node.setdefault("recentSignals", [])
            node_target = sr.find_merge_target(s, node["recentSignals"])
            if node_target is not None:
                sr.merge_into_existing(node_target, s)
            dirty_tracks.add(s["trackId"])
            existing_urls.add(key)
            continue
        base = f"sig-{s['date'].replace('-', '')}-{s['nodeId']}-{'cninfo' if s['sourceType'] == '巨潮PDF' else 'sec'}"
        sid = base
        k = 1
        while sid in existing_ids:
            k += 1
            sid = f"{base}-{k}"
        entry = dict(s, id=sid)
        entry["signal_type"] = admit["signal_type"]
        entry["legacy"] = False
        entry["type"] = sr.SIGNAL_TYPE_TO_LEGACY_TYPE.get(admit["signal_type"], entry.get("type") or "代表公司动态")
        sr.ensure_sources(entry)
        updates["signals"].append(entry)
        existing_urls.add(key)
        existing_ids.add(sid)
        node = next(n for n in tracks[s["trackId"]]["nodes"] if n["id"] == s["nodeId"])
        node.setdefault("recentSignals", [])
        if not any(norm_url(x.get("sourceUrl", "")) == key for x in node["recentSignals"]):
            node["recentSignals"].append({k2: v for k2, v in entry.items() if k2 not in ("trackId", "nodeId")})
            node["recentSignals"].sort(key=lambda x: x.get("date", ""), reverse=True)
        dirty_tracks.add(s["trackId"])
        added[s["sourceType"]] += 1
    if added["巨潮PDF"] or added["SEC"] or dirty_tracks:
        updates["signals"].sort(key=lambda x: x.get("date", ""), reverse=True)
        dump_json(updates_path, updates)
        for item in manifest["tracks"]:
            if item["id"] in dirty_tracks:
                dump_json(atlas / item["file"], tracks[item["id"]])
    return added


def tag_source_types(atlas: Path, tracks: dict, manifest: dict) -> None:
    """给历史动态补 sourceType 徽标字段（巨潮PDF / SEC / RSS）。"""
    updates_path = atlas / "data" / "updates.json"
    updates = load_json(updates_path)
    changed = False
    for s in updates.get("signals", []):
        st = signal_source_type(s)
        if s.get("sourceType") != st:
            s["sourceType"] = st
            changed = True
    if changed:
        dump_json(updates_path, updates)
    by_url = {norm_url(s.get("sourceUrl", "")): s.get("sourceType") for s in updates.get("signals", [])}
    for item in manifest["tracks"]:
        tr = tracks[item["id"]]
        dirty = False
        for n in tr["nodes"]:
            for s in n.get("recentSignals", []) or []:
                st = by_url.get(norm_url(s.get("sourceUrl", ""))) or signal_source_type(s)
                if s.get("sourceType") != st:
                    s["sourceType"] = st
                    dirty = True
        if dirty:
            dump_json(atlas / item["file"], tr)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def run_growth(atlas: Path, china: dict, feeds: dict, dry_run: bool = False, quiet: bool = False) -> dict:
    now = shanghai_now()
    today = now.date().isoformat()
    data = atlas / "data"
    state_path = data / "growth_state.json"
    state = load_json(state_path) if state_path.exists() else {}
    first_seen: dict[str, str] = dict(state.get("firstSeen", {}))
    baseline = not first_seen
    baseline_date = state.get("baselineDate") or today

    manifest, tracks, node_track, eco, curated_links, unmapped = map_companies(atlas, china)

    new_companies = 0
    for nid, lst in eco.items():
        for c in lst:
            code = c["code"]
            if code not in first_seen:
                first_seen[code] = today
                if not baseline:
                    new_companies += 1
            c["firstSeen"] = first_seen[code]
            try:
                age = (now.date() - dt.date.fromisoformat(first_seen[code])).days
            except ValueError:
                age = 999
            # 基线批次（首次建立时已在库的公司）不算「新收录」；之后新增且在 14 天内的才标记
            c["isNew"] = first_seen[code] != baseline_date and age <= NEW_DAYS
    for link in curated_links.values():
        code = link["code"]
        if code not in first_seen:
            first_seen[code] = today
        link["firstSeen"] = first_seen[code]

    code_node = company_node_index(eco, curated_links, china)
    sigs = filing_signals(feeds, code_node, node_track, tracks)
    if dry_run:
        added = {"巨潮PDF": 0, "SEC": 0}
    else:
        added = merge_filing_signals(atlas, tracks, manifest, sigs)
        # reload tracks after writes
        manifest, tracks, node_track, _ = build_node_lookup(atlas)
        tag_source_types(atlas, tracks, manifest)
        manifest, tracks, node_track, _ = build_node_lookup(atlas)

    updates = load_json(data / "updates.json")
    sig_counts = {"巨潮PDF": 0, "SEC": 0, "RSS": 0}
    for s in updates.get("signals", []):
        sig_counts[signal_source_type(s)] = sig_counts.get(signal_source_type(s), 0) + 1

    # curated counts
    curated_total = 0
    track_stats = {}
    node_stats = {}
    for tid, tr in tracks.items():
        cur = 0
        ec = 0
        for n in tr["nodes"]:
            comps = n.get("companies") or {}
            cn = sum(len(comps.get(b, []) or []) for b in ("overseas", "domesticListed", "domesticPrivate"))
            cur += cn
            ec += len(eco.get(n["id"], []))
            node_stats[n["id"]] = {
                "trackId": tid, "name": n["name"], "curated": cn,
                "ecosystem": len(eco.get(n["id"], [])),
                "newEcosystem": sum(1 for c in eco.get(n["id"], []) if c.get("isNew")),
                "signals": len(n.get("recentSignals", []) or []),
            }
        curated_total += cur
        track_stats[tid] = {"name": tr["name"], "nodes": len(tr["nodes"]), "curated": cur, "ecosystem": ec,
                            "signals": sum(1 for s in updates.get("signals", []) if s.get("trackId") == tid)}

    eco_total = sum(len(v) for v in eco.values())
    pool_groups = {}
    for u in unmapped:
        key = f"{u['sector']}|{u['subseg']}"
        g = pool_groups.setdefault(key, {"sector": u["sector"], "subseg": u["subseg"], "count": 0, "samples": []})
        g["count"] += 1
        if len(g["samples"]) < 6:
            g["samples"].append(u["name"])
    pool = sorted(pool_groups.values(), key=lambda x: (-x["count"], x["sector"], x["subseg"]))

    log = list(state.get("growth_log", []))
    entry = {
        "at": now.strftime("%Y-%m-%d %H:%M"),
        "tz": "UTC+8",
        "baseline": baseline,
        "newCompanies": new_companies,
        "newCninfo": added["巨潮PDF"],
        "newSec": added["SEC"],
        "ecosystemTotal": eco_total,
        "signalsTotal": len(updates.get("signals", [])),
        "chinaSourceUpdated": china.get("updated_at_shanghai", ""),
        "feedSourceUpdated": feeds.get("updated_at_shanghai", "") if isinstance(feeds, dict) else "",
    }
    if not dry_run:
        log.insert(0, entry)
        log = log[:LOG_KEEP]

    # compact ecosystem dataset with lookup tables
    boards, subsegs, industries, reasons = [], [], [], []
    def li(table, v):
        if v not in table:
            table.append(v)
        return table.index(v)
    compact_nodes = {}
    for nid, lst in eco.items():
        if not lst:
            continue
        compact_nodes[nid] = [[c["code"], c["name"], li(boards, c["board"]), li(subsegs, c["subseg"]),
                               li(industries, c["industry"]), c["firstSeen"], 1 if c["isNew"] else 0,
                               li(reasons, c["mapReason"]), c.get("url", "")] for c in lst]
    eco_doc = {
        "generatedBy": "scripts/growth_engine.py",
        "updatedAt": now.strftime("%Y-%m-%d %H:%M"),
        "source": "tongshi-tube data/china_hardtech.json",
        "sourceUpdated": china.get("updated_at_shanghai", ""),
        "total": eco_total,
        "fields": ["code", "name", "board", "subseg", "industry", "firstSeen", "isNew", "mapReason", "url"],
        "lookups": {"boards": boards, "boardLabels": BOARD_LABEL, "subsegs": subsegs, "industries": industries, "mapReasons": reasons},
        "nodes": compact_nodes,
        "curatedLinks": sorted(curated_links.values(), key=lambda x: (x["nodeId"], x["code"])),
    }
    growth_doc = {
        "generatedBy": "scripts/growth_engine.py",
        "lastSyncAt": now.strftime("%Y-%m-%d %H:%M") if not dry_run else state.get("lastSyncAt", ""),
        "timezone": "Asia/Shanghai (UTC+8)",
        "baselineDate": state.get("baselineDate") or today,
        "firstSeen": dict(sorted(first_seen.items())),
        "growth_log": log,
        "totals": {
            "tracks": len(tracks),
            "nodes": sum(len(tr["nodes"]) for tr in tracks.values()),
            "curatedCompanies": curated_total,
            "curatedLinked": len(curated_links),
            "ecosystemCompanies": eco_total,
            "chinaHardtechTotal": len(china.get("companies", [])),
            "unmapped": len(unmapped),
            "signals": sig_counts,
            "signalsTotal": len(updates.get("signals", [])),
        },
        "trackStats": track_stats,
        "nodeStats": node_stats,
        "unmapped_pool": {"total": len(unmapped), "groups": pool},
    }
    if not dry_run:
        dump_json(data / "ecosystem_companies.json", eco_doc, compact=True)
        dump_json(state_path, growth_doc)
    if not quiet:
        print(f"[growth] tracks {len(tracks)} · nodes {growth_doc['totals']['nodes']} · ecosystem {eco_total} · "
              f"curated links {len(curated_links)} · unmapped {len(unmapped)} · new companies {new_companies} · "
              f"+CNINFO {added['巨潮PDF']} · +SEC {added['SEC']} · signals {sig_counts}")
    return {"added": added, "newCompanies": new_companies, "ecosystem": eco_total}

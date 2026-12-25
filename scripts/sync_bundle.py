#!/usr/bin/env python3
"""
Sync data/manifest.json, data/tracks/*.json, and data/updates.json into:
  1. data/bundle.js        — zero-CORS offline bundle for file:// opening
  2. data/node_keywords.json — flat keyword & company index for zero-LLM Python signal matching
Zero external dependencies (Python standard library only).
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MANIFEST_PATH = DATA_DIR / "manifest.json"
UPDATES_PATH = DATA_DIR / "updates.json"
BUNDLE_PATH = DATA_DIR / "bundle.js"
KEYWORDS_PATH = DATA_DIR / "node_keywords.json"


def clean_company_name(raw: str) -> list[str]:
    """Extract clean canonical company names & aliases from display strings like '台积电（TSMC）'."""
    text = raw.strip()
    if not text or any(x in text for x in ["初创", "新锐", "创业公司", "团队", "生态", "配套", "聚焦", "专注", "各类", "国内头部"]):
        return []
    names = []
    # Split parenthetical alias if short and meaningful
    m = re.match(r"^([^（(]+)[（(]([^）)]+)[）)]$", text)
    if m:
        main = m.group(1).strip()
        sub = m.group(2).strip()
        if main:
            names.append(main)
        if sub and len(sub) <= 24 and not any(k in sub for k in ["注：", "布局", "参股", "自研", "退出", "领先", "霸主", "龙头", "港股", "分销", "核心", "旗下", "原 "]):
            names.append(sub)
    else:
        names.append(text)
    return [n for n in names if len(n) >= 2]


def extract_keywords(node: dict) -> list[str]:
    """Build deterministic high-signal keyword list for zero-LLM Python matching."""
    kws = []
    seen = set()

    def add(s: str):
        s = s.strip()
        if not s or len(s) < 2:
            return
        low = s.lower()
        if low not in seen:
            seen.add(low)
            kws.append(s)

    add(node.get("name", ""))
    # Split Chinese/English parentheticals and slashes in name & enName
    for field in [node.get("name", ""), node.get("enName", "")]:
        for part in re.split(r"[（()）/|｜、与及：:]", field):
            p = part.strip()
            if len(p) >= 2:
                add(p)
    for seg in node.get("subSegments", []):
        add(seg)
        for part in re.split(r"[（()）/|｜、]", seg):
            p = part.strip()
            if len(p) >= 2:
                add(p)
    for route in node.get("techRoutes", []):
        rname = route.get("name", "")
        if rname:
            for part in re.split(r"[（()）/|｜+＋]", rname):
                p = part.strip()
                if 2 <= len(p) <= 20:
                    add(p)
    return kws


# 新赛道关键词抽取会拆出过于宽泛的词（如「结构」「电磁」「数据库」），容易误匹配无关资讯，统一剔除
GENERIC_NODE_KEYWORDS = {
    "结构", "流体", "电磁", "仿真软件", "数据库", "网络安全", "软件", "工业", "操作系统",
    "卫星", "航空", "航天", "医疗", "医药", "器械", "临床", "医院", "诊断", "生物",
    "发动机", "材料", "应用", "服务", "平台", "设备", "系统",
}
NEW_TRACK_IDS = {"aerospace-commercial", "medtech-biotech", "industrial-software-eda"}


def main():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    updates = (
        json.loads(UPDATES_PATH.read_text(encoding="utf-8"))
        if UPDATES_PATH.exists()
        else {"version": "1.0.0", "lastUpdated": manifest.get("updatedAt", ""), "signals": []}
    )

    tracks = {}
    keyword_index = {
        "generatedFrom": "scripts/sync_bundle.py",
        "updatedAt": manifest.get("updatedAt", ""),
        "trackCount": len(manifest["tracks"]),
        "nodeCount": 0,
        "tracks": [],
        "nodes": [],
    }

    total_nodes = 0
    for item in manifest["tracks"]:
        track_path = ROOT / item["file"]
        track_data = json.loads(track_path.read_text(encoding="utf-8"))
        tracks[track_data["id"]] = track_data
        nodes = track_data.get("nodes", [])
        total_nodes += len(nodes)
        item["nodeCount"] = len(nodes)

        keyword_index["tracks"].append({
            "trackId": track_data["id"],
            "code": track_data.get("code", ""),
            "name": track_data["name"],
            "shortName": track_data.get("shortName", track_data["name"]),
            "nodeCount": len(nodes),
        })

        for node in nodes:
            comp_raw = node.get("companies", {})
            companies = []
            seen_c = set()
            for bucket in ["overseas", "domesticListed", "domesticPrivate"]:
                for entry in comp_raw.get(bucket, []):
                    for cname in clean_company_name(entry):
                        if cname.lower() not in seen_c:
                            seen_c.add(cname.lower())
                            companies.append(cname)

            keyword_index["nodes"].append({
                "trackId": track_data["id"],
                "trackName": track_data["name"],
                "nodeId": node["id"],
                "name": node["name"],
                "enName": node.get("enName", ""),
                "layer": node.get("layer", ""),
                "domesticStatus": node.get("domesticStatus", ""),
                "vcOpportunity": node.get("vcOpportunity", ""),
                "keywords": [k for k in extract_keywords(node) if not (track_data["id"] in NEW_TRACK_IDS and k in GENERIC_NODE_KEYWORDS)],
                "companies": companies,
            })

    keyword_index["nodeCount"] = total_nodes

    payload = {
        "manifest": manifest,
        "tracks": tracks,
        "updates": updates,
    }
    eco_path = DATA_DIR / "ecosystem_companies.json"
    growth_path = DATA_DIR / "growth_state.json"
    if eco_path.exists():
        eco = json.loads(eco_path.read_text(encoding="utf-8"))
        # 紧凑格式：nodes 内为数组行 + lookups 查表，前端按 fields 解码
        payload["ecosystem"] = eco
    if growth_path.exists():
        growth = json.loads(growth_path.read_text(encoding="utf-8"))
        growth = dict(growth)
        growth.pop("firstSeen", None)  # firstSeen 已随生态标的逐条给出，bundle 中省略以控制体积
        payload["growth"] = growth
    js_content = (
        "// Auto-generated by scripts/sync_bundle.py — DO NOT EDIT DIRECTLY\n"
        "// Enables 100% offline file:// usage without CORS errors while keeping JSON files as source of truth.\n"
        "window.__HARDTECH_ATLAS_BUNDLE__ = "
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )
    BUNDLE_PATH.write_text(js_content, encoding="utf-8")
    KEYWORDS_PATH.write_text(
        json.dumps(keyword_index, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"Synced {len(tracks)} tracks, {total_nodes} nodes, {len(updates.get('signals', []))} signals -> "
        f"{BUNDLE_PATH.name} ({len(js_content):,} B) & {KEYWORDS_PATH.name} ({KEYWORDS_PATH.stat().st_size:,} B)"
    )


if __name__ == "__main__":
    main()

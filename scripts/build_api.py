#!/usr/bin/env python3
"""
从 data/ 生成 GitHub Pages 可直接访问的静态 JSON API（纯标准库）。

输出目录 api/：
  index.json
  tracks.json
  tracks/<track_id>.json
  nodes/<node_id>.json
  companies.json
  signals/latest.json
  signals/by-month/<YYYY-MM>.json
  signals/by-type/<signal_type>.json

输出确定性：键排序、固定缩进；generated_at 取数据内时间戳，不用墙上时钟。
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_VERSION = "1.0.0"
LATEST_N = 50
SIGNAL_TYPES = (
    "funding",
    "mass_production_or_design_win",
    "tech_breakthrough",
    "policy",
)
BOARD_LABEL = {"star": "科创板", "chinext": "创业板", "main": "主板", "bse": "北交所", "hk": "港股"}


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def public_signal(sig: dict) -> dict:
    keys = (
        "id", "date", "trackId", "nodeId", "type", "signal_type", "legacy",
        "title", "summary", "sourceName", "sourceUrl", "sourceType",
        "sources", "source_count", "impact", "contributor",
    )
    out = {k: sig[k] for k in keys if k in sig}
    return out


def decode_ecosystem(eco: dict) -> list[dict]:
    if not eco:
        return []
    fields = eco.get("fields") or []
    lookups = eco.get("lookups") or {}
    boards = lookups.get("boards") or []
    labels = lookups.get("boardLabels") or BOARD_LABEL
    rows = []
    for nid, items in (eco.get("nodes") or {}).items():
        for row in items:
            rec = dict(zip(fields, row))
            board = rec.get("board")
            if isinstance(board, int) and 0 <= board < len(boards):
                board = boards[board]
            rows.append({
                "name": rec.get("name") or "",
                "code": rec.get("code") or "",
                "ticker": rec.get("code") or "",
                "board": board or "",
                "boardLabel": labels.get(board, board or ""),
                "nodeIds": [nid],
                "kind": "ecosystem",
            })
    return rows


def curated_companies(tracks: dict, eco: dict) -> list[dict]:
    links = {(l.get("nodeId"), l.get("label")): l for l in (eco or {}).get("curatedLinks") or []}
    out = []
    for tid, tr in tracks.items():
        for node in tr.get("nodes") or []:
            comps = node.get("companies") or {}
            for bucket, board in (("overseas", "overseas"), ("domesticListed", "listed"), ("domesticPrivate", "private")):
                for raw in comps.get(bucket) or []:
                    name = str(raw).strip()
                    if not name:
                        continue
                    link = links.get((node["id"], name)) or {}
                    code = link.get("code") or ""
                    out.append({
                        "name": name,
                        "code": code,
                        "ticker": code,
                        "board": link.get("board") or board,
                        "boardLabel": BOARD_LABEL.get(link.get("board") or "", board),
                        "nodeIds": [node["id"]],
                        "trackIds": [tid],
                        "kind": "curated",
                    })
    return out


def merge_company_index(rows: list[dict]) -> list[dict]:
    merged: dict[tuple, dict] = {}
    for row in rows:
        key = (row.get("name") or "", row.get("code") or "", row.get("kind") or "")
        if key not in merged:
            merged[key] = {
                "name": row.get("name") or "",
                "code": row.get("code") or "",
                "ticker": row.get("ticker") or row.get("code") or "",
                "board": row.get("board") or "",
                "boardLabel": row.get("boardLabel") or "",
                "nodeIds": [],
                "trackIds": [],
                "kind": row.get("kind") or "",
            }
        for nid in row.get("nodeIds") or []:
            if nid not in merged[key]["nodeIds"]:
                merged[key]["nodeIds"].append(nid)
        for tid in row.get("trackIds") or []:
            if tid not in merged[key]["trackIds"]:
                merged[key]["trackIds"].append(tid)
    items = list(merged.values())
    for it in items:
        it["nodeIds"] = sorted(it["nodeIds"])
        it["trackIds"] = sorted(it["trackIds"])
    items.sort(key=lambda x: (x["name"], x["code"], x["kind"]))
    return items


def build(root: Path = ROOT, out_dir: Path | None = None) -> dict:
    data = root / "data"
    api = out_dir or (root / "api")
    if api.exists():
        shutil.rmtree(api)
    api.mkdir(parents=True)

    manifest = load(data / "manifest.json")
    updates = load(data / "updates.json")
    eco = load(data / "ecosystem_companies.json") if (data / "ecosystem_companies.json").exists() else {}
    tracks = {}
    for item in manifest["tracks"]:
        tracks[item["id"]] = load(root / item["file"])

    signals = [public_signal(s) for s in (updates.get("signals") or [])]
    signals.sort(key=lambda s: (s.get("date") or "", s.get("id") or ""), reverse=True)

    generated_at = updates.get("lastUpdated") or manifest.get("updatedAt") or ""
    node_count = sum(len(tr.get("nodes") or []) for tr in tracks.values())
    curated_count = 0
    for tr in tracks.values():
        for n in tr.get("nodes") or []:
            comps = n.get("companies") or {}
            curated_count += sum(len(comps.get(b) or []) for b in ("overseas", "domesticListed", "domesticPrivate"))

    months = sorted({(s.get("date") or "")[:7] for s in signals if (s.get("date") or "")[:7]})
    type_counts = {t: 0 for t in SIGNAL_TYPES}
    type_counts["legacy"] = 0
    for s in signals:
        if s.get("legacy") or not s.get("signal_type"):
            type_counts["legacy"] += 1
        elif s.get("signal_type") in type_counts:
            type_counts[s["signal_type"]] += 1

    endpoints = [
        "api/index.json",
        "api/tracks.json",
        "api/tracks/<track_id>.json",
        "api/nodes/<node_id>.json",
        "api/companies.json",
        "api/signals/latest.json",
        "api/signals/by-month/<YYYY-MM>.json",
        "api/signals/by-type/<signal_type>.json",
    ]
    index_doc = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "counts": {
            "tracks": len(tracks),
            "nodes": node_count,
            "signals": len(signals),
            "curated_companies": curated_count,
            "ecosystem_companies": eco.get("total") or 0,
            "signal_types": type_counts,
        },
        "endpoints": endpoints,
        "months": months,
        "signal_types": list(SIGNAL_TYPES),
        "latest_n": LATEST_N,
    }
    dump(api / "index.json", index_doc)

    tracks_index = []
    for item in manifest["tracks"]:
        tr = tracks[item["id"]]
        tracks_index.append({
            "id": tr["id"],
            "code": tr.get("code") or item.get("code"),
            "name": tr["name"],
            "shortName": tr.get("shortName") or item.get("shortName"),
            "summary": tr.get("overview") or item.get("summary") or "",
            "nodeCount": len(tr.get("nodes") or []),
            "accent": tr.get("accent") or item.get("accent"),
        })
        node_summaries = []
        for n in tr.get("nodes") or []:
            node_sigs = [s for s in signals if s.get("nodeId") == n["id"]]
            node_summaries.append({
                "id": n["id"],
                "name": n.get("name"),
                "enName": n.get("enName"),
                "layer": n.get("layer"),
                "oneLiner": n.get("oneLiner"),
                "domesticStatus": n.get("domesticStatus"),
                "techBarrier": n.get("techBarrier"),
                "vcOpportunity": n.get("vcOpportunity"),
                "signalCount": len(node_sigs),
            })
            dump(api / "nodes" / f"{n['id']}.json", {
                "trackId": tr["id"],
                "trackName": tr["name"],
                "node": n,
                "signals": node_sigs,
            })
        dump(api / "tracks" / f"{tr['id']}.json", {
            "track": {k: tr[k] for k in tr if k != "nodes"},
            "nodes": tr.get("nodes") or [],
            "nodeSummaries": node_summaries,
        })
    dump(api / "tracks.json", {"generated_at": generated_at, "tracks": tracks_index})

    companies = merge_company_index(curated_companies(tracks, eco) + decode_ecosystem(eco))
    # fill trackIds for ecosystem rows
    node_track = {n["id"]: tid for tid, tr in tracks.items() for n in tr.get("nodes") or []}
    for c in companies:
        if not c["trackIds"]:
            c["trackIds"] = sorted({node_track[n] for n in c["nodeIds"] if n in node_track})
    dump(api / "companies.json", {"generated_at": generated_at, "count": len(companies), "companies": companies})

    dump(api / "signals" / "latest.json", {
        "generated_at": generated_at,
        "limit": LATEST_N,
        "count": min(LATEST_N, len(signals)),
        "signals": signals[:LATEST_N],
    })
    for month in months:
        month_sigs = [s for s in signals if (s.get("date") or "").startswith(month)]
        dump(api / "signals" / "by-month" / f"{month}.json", {
            "generated_at": generated_at,
            "month": month,
            "count": len(month_sigs),
            "signals": month_sigs,
        })
    for st in SIGNAL_TYPES:
        typed = [s for s in signals if s.get("signal_type") == st and not s.get("legacy")]
        dump(api / "signals" / "by-type" / f"{st}.json", {
            "generated_at": generated_at,
            "signal_type": st,
            "count": len(typed),
            "signals": typed,
        })
    dump(api / "signals" / "by-type" / "legacy.json", {
        "generated_at": generated_at,
        "signal_type": "legacy",
        "count": type_counts["legacy"],
        "signals": [s for s in signals if s.get("legacy") or not s.get("signal_type")],
    })

    files = sorted(str(p.relative_to(api)) for p in api.rglob("*.json"))
    return {"files": len(files), "signals": len(signals), "nodes": node_count, "generated_at": generated_at}


def main() -> int:
    parser = argparse.ArgumentParser(description="Build static JSON API into api/")
    parser.add_argument("--out", default=None, help="Output directory (default: <repo>/api)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    stats = build(ROOT, Path(args.out) if args.out else None)
    if not args.quiet:
        print(f"api: {stats['files']} files · {stats['nodes']} nodes · {stats['signals']} signals · generated_at={stats['generated_at']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

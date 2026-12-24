#!/usr/bin/env python3
"""
HardTech Atlas — Zero-Dependency Incremental Update & Intelligence Ingestion Engine.

Usage:
  python3 scripts/ingest_update.py                      # Scan inbox/*.json
  python3 scripts/ingest_update.py path/to/pkg.json     # Process a specific JSON file
  python3 scripts/ingest_update.py --dry-run            # Validate & preview without writing
  python3 scripts/ingest_update.py --quiet              # Suppress non-error stdout (for cron)

Exit codes:
  0 — Success (updates applied or no-op / all duplicates skipped)
  1 — Validation error or sensitive-content redline triggered
  2 — CLI usage or file I/O error
"""
import argparse
import base64
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse, urlunparse

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
TRACKS_DIR = DATA_DIR / "tracks"
MANIFEST_PATH = DATA_DIR / "manifest.json"
UPDATES_PATH = DATA_DIR / "updates.json"
INBOX_DIR = ROOT / "inbox"
PROCESSED_DIR = INBOX_DIR / "processed"
SYNC_SCRIPT = ROOT / "scripts" / "sync_bundle.py"

VALID_SIGNAL_TYPES = {"技术突破", "量产进展", "国产替代", "新赛道扩展", "代表公司动态"}
VALID_DOMESTIC = {"深度卡脖子", "加速替代中", "基本自主"}
VALID_BARRIER = {"极高", "高", "中"}
VALID_VC = {"黄金切入", "结构性机会", "巨头红海"}
VALID_LAYERS = {"upstream", "midstream", "downstream"}

# Encoded sensitive-keyword guard so public repo code never prints private/internal names in plaintext
_SENSITIVE_B64 = [
    "6aG66J6N",          # internal firm short name
    "6aG66J6N6LWE5pys",  # internal firm full name
    "5bCR54i3",          # private nickname
    "QW9RaQ==",          # private alias
    "5YaF6YOoQlA=",      # internal BP
    "5pyq5YWs5byA5bC96LCD", # confidential diligence
]
SENSITIVE_TERMS = [base64.b64decode(x).decode("utf-8") for x in _SENSITIVE_B64]


def log(msg: str, quiet: bool = False):
    if not quiet:
        print(msg)


def normalize_url(url: str) -> str:
    if not url:
        return ""
    u = url.strip()
    try:
        p = urlparse(u)
        return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", p.query, ""))
    except Exception:
        return u.lower().rstrip("/")


def check_sensitive(obj, path="root") -> list[str]:
    hits = []
    if isinstance(obj, str):
        low = obj.lower()
        for term in SENSITIVE_TERMS:
            if term.lower() in low:
                hits.append(f"{path}: blocked sensitive term detected")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(check_sensitive(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(check_sensitive(item, f"{path}[{idx}]"))
    return hits


def validate_date(s: str) -> bool:
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", str(s or "")))


def load_state():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    updates = (
        json.loads(UPDATES_PATH.read_text(encoding="utf-8"))
        if UPDATES_PATH.exists()
        else {"version": "2.0.0", "lastUpdated": dt.date.today().isoformat(), "signals": []}
    )
    tracks = {}
    for item in manifest["tracks"]:
        tp = ROOT / item["file"]
        tracks[item["id"]] = json.loads(tp.read_text(encoding="utf-8"))
    return manifest, tracks, updates


def is_duplicate_signal(sig: dict, existing_signals: list[dict]) -> bool:
    new_url = normalize_url(sig.get("sourceUrl", ""))
    new_key = (sig.get("title", "").strip().lower(), sig.get("date", "").strip())
    for ex in existing_signals:
        if sig.get("id") and ex.get("id") == sig.get("id"):
            return True
        ex_url = normalize_url(ex.get("sourceUrl", ""))
        if new_url and ex_url and new_url == ex_url:
            return True
        ex_key = (ex.get("title", "").strip().lower(), ex.get("date", "").strip())
        if new_key[0] and new_key == ex_key:
            return True
    return False


def validate_and_apply_op(op: dict, manifest: dict, tracks: dict, updates: dict, stats: dict) -> list[str]:
    errors = []
    action = op.get("op")
    if action == "append_signal":
        req = ["date", "trackId", "nodeId", "type", "title", "summary", "sourceName"]
        for f in req:
            if not op.get(f):
                errors.append(f"append_signal missing required field '{f}'")
        if errors:
            return errors
        if not validate_date(op["date"]):
            errors.append(f"invalid date format: {op['date']} (expected YYYY-MM-DD)")
        if op["type"] not in VALID_SIGNAL_TYPES:
            errors.append(f"invalid signal type '{op['type']}', allowed: {sorted(VALID_SIGNAL_TYPES)}")
        tid, nid = op["trackId"], op["nodeId"]
        if tid not in tracks:
            errors.append(f"unknown trackId '{tid}'")
            return errors
        node = next((n for n in tracks[tid]["nodes"] if n["id"] == nid), None)
        if node is None:
            errors.append(f"unknown nodeId '{nid}' in track '{tid}'")
            return errors
        if errors:
            return errors

        if is_duplicate_signal(op, updates["signals"]):
            stats["skipped_duplicates"] += 1
            return []

        sig_id = op.get("id") or f"sig-{op['date'].replace('-', '')}-{nid}-{len(updates['signals']) + 1}"
        entry = {
            "id": sig_id,
            "date": op["date"],
            "trackId": tid,
            "nodeId": nid,
            "type": op["type"],
            "title": op["title"].strip(),
            "summary": op["summary"].strip(),
            "sourceName": op["sourceName"].strip(),
            "sourceUrl": op.get("sourceUrl", "").strip(),
            "impact": op.get("impact", "").strip(),
            "contributor": op.get("contributor", "通事情报源").strip(),
        }
        updates["signals"].insert(0, entry)
        updates["signals"].sort(key=lambda x: x.get("date", ""), reverse=True)

        node.setdefault("recentSignals", [])
        node_sig = {k: v for k, v in entry.items() if k not in ("trackId", "nodeId")}
        if not is_duplicate_signal(node_sig, node["recentSignals"]):
            node["recentSignals"].insert(0, node_sig)
            node["recentSignals"].sort(key=lambda x: x.get("date", ""), reverse=True)
        if entry["date"] > node.get("lastUpdated", ""):
            node["lastUpdated"] = entry["date"]
        stats["signals_added"] += 1
        stats["dirty_tracks"].add(tid)
        stats["dirty_updates"] = True

    elif action == "patch_node":
        tid, nid = op.get("trackId"), op.get("nodeId")
        patch = op.get("patch")
        if not tid or not nid or not isinstance(patch, dict):
            return ["patch_node requires trackId, nodeId, and dict 'patch'"]
        if tid not in tracks:
            return [f"unknown trackId '{tid}'"]
        node = next((n for n in tracks[tid]["nodes"] if n["id"] == nid), None)
        if node is None:
            return [f"unknown nodeId '{nid}' in track '{tid}'"]
        if "domesticStatus" in patch and patch["domesticStatus"] not in VALID_DOMESTIC:
            return [f"invalid domesticStatus '{patch['domesticStatus']}'"]
        if "techBarrier" in patch and patch["techBarrier"] not in VALID_BARRIER:
            return [f"invalid techBarrier '{patch['techBarrier']}'"]
        if "vcOpportunity" in patch and patch["vcOpportunity"] not in VALID_VC:
            return [f"invalid vcOpportunity '{patch['vcOpportunity']}'"]
        for k, v in patch.items():
            if k == "companies" and isinstance(v, dict):
                node.setdefault("companies", {})
                for bucket, arr in v.items():
                    if isinstance(arr, list):
                        existing = node["companies"].setdefault(bucket, [])
                        for item in arr:
                            if item not in existing:
                                existing.append(item)
            else:
                node[k] = v
        node["lastUpdated"] = op.get("date") or dt.date.today().isoformat()
        stats["nodes_patched"] += 1
        stats["dirty_tracks"].add(tid)

    elif action == "add_node":
        tid = op.get("trackId")
        node = op.get("node")
        if not tid or not isinstance(node, dict):
            return ["add_node requires trackId and dict 'node'"]
        if tid not in tracks:
            return [f"unknown trackId '{tid}'"]
        req = ["id", "name", "layer", "oneLiner", "domesticStatus", "techBarrier", "vcOpportunity"]
        for f in req:
            if not node.get(f):
                errors.append(f"add_node.node missing required field '{f}'")
        if node.get("layer") not in VALID_LAYERS:
            errors.append(f"invalid layer '{node.get('layer')}'")
        if errors:
            return errors
        if any(n["id"] == node["id"] for n in tracks[tid]["nodes"]):
            stats["skipped_duplicates"] += 1
            return []
        node.setdefault("recentSignals", [])
        node.setdefault("lastUpdated", op.get("date") or dt.date.today().isoformat())
        tracks[tid]["nodes"].append(node)
        stats["nodes_added"] += 1
        stats["dirty_tracks"].add(tid)

    elif action == "add_track":
        track = op.get("track")
        if not isinstance(track, dict) or not track.get("id") or not track.get("name"):
            return ["add_track requires dict 'track' with id and name"]
        tid = track["id"]
        if tid in tracks:
            stats["skipped_duplicates"] += 1
            return []
        rel_file = f"data/tracks/{tid}.json"
        track.setdefault("nodes", [])
        tracks[tid] = track
        manifest["tracks"].append({
            "id": tid,
            "file": rel_file,
            "name": track["name"],
            "shortName": track.get("shortName", track["name"]),
            "code": track.get("code", f"T{len(manifest['tracks']) + 1:02d}"),
            "accent": track.get("accent", "#2563EB"),
            "summary": track.get("overview", ""),
            "nodeCount": len(track["nodes"]),
        })
        stats["tracks_added"] += 1
        stats["dirty_tracks"].add(tid)
        stats["dirty_manifest"] = True

    else:
        return [f"unsupported op '{action}' (expected append_signal, patch_node, add_node, add_track)"]

    return errors


def main():
    parser = argparse.ArgumentParser(description="Ingest structured hard-tech intelligence packages into HardTech Atlas.")
    parser.add_argument("files", nargs="*", help="Optional JSON file(s) to ingest; defaults to scanning inbox/*.json")
    parser.add_argument("--dry-run", action="store_true", help="Validate and report without writing any files")
    parser.add_argument("--quiet", action="store_true", help="Suppress non-error output")
    args = parser.parse_args()

    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    if args.files:
        targets = [Path(f).resolve() for f in args.files]
        for t in targets:
            if not t.exists() or not t.is_file():
                print(f"ERROR: file not found: {t}", file=sys.stderr)
                sys.exit(2)
    else:
        targets = sorted(INBOX_DIR.glob("*.json"))

    if not targets:
        log("No pending JSON packages in inbox/.", args.quiet)
        sys.exit(0)

    manifest, tracks, updates = load_state()
    stats = {
        "signals_added": 0,
        "nodes_patched": 0,
        "nodes_added": 0,
        "tracks_added": 0,
        "skipped_duplicates": 0,
        "dirty_tracks": set(),
        "dirty_updates": False,
        "dirty_manifest": False,
    }

    all_errors = []
    processed_files = []

    for fp in targets:
        try:
            pkg = json.loads(fp.read_text(encoding="utf-8"))
        except Exception as exc:
            all_errors.append(f"{fp.name}: invalid JSON ({exc})")
            continue

        sens_hits = check_sensitive(pkg, fp.name)
        if sens_hits:
            all_errors.extend(sens_hits)
            continue

        ops = pkg.get("operations") if isinstance(pkg, dict) and "operations" in pkg else ([pkg] if isinstance(pkg, dict) else pkg)
        if not isinstance(ops, list):
            all_errors.append(f"{fp.name}: expected JSON object or array of operations")
            continue

        file_errs = []
        for idx, op in enumerate(ops):
            if not isinstance(op, dict):
                file_errs.append(f"{fp.name}[{idx}]: operation must be an object")
                continue
            errs = validate_and_apply_op(op, manifest, tracks, updates, stats)
            file_errs.extend([f"{fp.name}[{idx}]: {e}" for e in errs])

        if file_errs:
            all_errors.extend(file_errs)
        else:
            processed_files.append(fp)

    if all_errors:
        for e in all_errors:
            print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    changed = bool(stats["dirty_tracks"] or stats["dirty_updates"] or stats["dirty_manifest"])
    summary = (
        f"{'[DRY-RUN] ' if args.dry_run else ''}Processed {len(processed_files)} file(s): "
        f"+{stats['signals_added']} signals, ~{stats['nodes_patched']} patched, "
        f"+{stats['nodes_added']} nodes, +{stats['tracks_added']} tracks, "
        f"{stats['skipped_duplicates']} duplicate(s) skipped."
    )

    if args.dry_run:
        log(summary, args.quiet)
        sys.exit(0)

    if changed:
        today = dt.date.today().isoformat()
        updates["lastUpdated"] = max([today] + [s.get("date", "") for s in updates["signals"]])
        manifest["updatedAt"] = updates["lastUpdated"]

        for tid in stats["dirty_tracks"]:
            item = next(x for x in manifest["tracks"] if x["id"] == tid)
            tp = ROOT / item["file"]
            tp.write_text(json.dumps(tracks[tid], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if stats["dirty_updates"]:
            UPDATES_PATH.write_text(json.dumps(updates, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        # Sync offline bundle.js & node_keywords.json
        res = subprocess.run([sys.executable, str(SYNC_SCRIPT)], capture_output=True, text=True)
        if res.returncode != 0:
            print(f"ERROR: sync_bundle.py failed: {res.stderr}", file=sys.stderr)
            sys.exit(2)

    # Archive processed inbox files
    for fp in processed_files:
        if fp.parent == INBOX_DIR:
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = PROCESSED_DIR / f"{stamp}_{fp.name}"
            shutil.move(str(fp), str(dest))

    log(summary, args.quiet)
    sys.exit(0)


if __name__ == "__main__":
    main()

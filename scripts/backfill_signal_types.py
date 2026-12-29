#!/usr/bin/env python3
"""
回填历史信号的 signal_type / legacy 标记（纯标准库）。

- 不删除任何历史条目
- 规则能明确分类且具备 URL、日期、节点映射 → 写入 signal_type，legacy=false
- 其余标记 legacy=true；若已有明确 signal_type 则保留，否则不写或置空
- 同步更新各节点 recentSignals
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import signal_rules as sr  # noqa: E402

DATA = ROOT / "data"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def apply_to_signal(sig: dict, index: dict) -> str:
    result = sr.classify_existing_signal(sig, index)
    if result["confident"]:
        sig["signal_type"] = result["signal_type"]
        sig["legacy"] = False
        sr.ensure_sources(sig)
        return result["signal_type"]
    sig["legacy"] = True
    if result.get("signal_type") and not sig.get("signal_type"):
        # 分类得出类型但缺 URL/日期/节点时，仍不把不完整条目当成新规则信号
        pass
    if "signal_type" in sig and not result["confident"]:
        # 历史回填以当前规则为准：不够明确则不保留误填类型
        sig.pop("signal_type", None)
    sr.ensure_sources(sig)
    return "legacy"


def backfill(root: Path = ROOT) -> dict:
    data = root / "data"
    kw = load(data / "node_keywords.json")
    index = sr.load_keyword_index(kw)
    updates = load(data / "updates.json")
    counts = {t: 0 for t in sr.SIGNAL_TYPES}
    counts["legacy"] = 0
    by_url = {}
    for sig in updates.get("signals") or []:
        kind = apply_to_signal(sig, index)
        counts[kind] = counts.get(kind, 0) + 1
        url = (sig.get("sourceUrl") or "").rstrip("/").lower()
        if url:
            by_url[url] = sig

    manifest = load(data / "manifest.json")
    for item in manifest["tracks"]:
        tp = root / item["file"]
        track = load(tp)
        dirty = False
        for node in track.get("nodes") or []:
            for sig in node.get("recentSignals") or []:
                url = (sig.get("sourceUrl") or "").rstrip("/").lower()
                src = by_url.get(url)
                if src:
                    for key in ("signal_type", "legacy", "sources", "source_count"):
                        if key in src:
                            if sig.get(key) != src.get(key):
                                sig[key] = src[key]
                                dirty = True
                        elif key in sig and key not in src:
                            sig.pop(key, None)
                            dirty = True
                else:
                    before = (sig.get("signal_type"), sig.get("legacy"))
                    apply_to_signal(sig, index)
                    if (sig.get("signal_type"), sig.get("legacy")) != before:
                        dirty = True
        if dirty:
            dump(tp, track)

    dump(data / "updates.json", updates)
    counts["total"] = len(updates.get("signals") or [])
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill signal_type / legacy on existing atlas signals")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    counts = backfill()
    if not args.quiet:
        print(
            "backfill: total={total} funding={funding} mass_production_or_design_win={mass_production_or_design_win} "
            "tech_breakthrough={tech_breakthrough} policy={policy} legacy={legacy}".format(**counts)
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

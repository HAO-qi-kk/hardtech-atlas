#!/usr/bin/env python3
"""Unit tests for the 8-track HardTech Atlas and the pure-stdlib self-growing engine."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT / "scripts"))
import growth_engine as ge  # noqa: E402

ORIGINAL = ["ai-server-packaging", "liquid-cooling-optics", "embodied-ai-robotics", "solid-state-materials", "semi-equipment-parts"]
NEW = {"aerospace-commercial": 11, "medtech-biotech": 11, "industrial-software-eda": 9}


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


class TestTracks(unittest.TestCase):
    def test_manifest_has_8_tracks(self):
        m = load(DATA / "manifest.json")
        ids = [t["id"] for t in m["tracks"]]
        self.assertEqual(len(ids), 8)
        self.assertEqual(ids[:5], ORIGINAL)
        for t in NEW:
            self.assertIn(t, ids)

    def test_node_counts_and_schema(self):
        m = load(DATA / "manifest.json")
        total = 0
        required = {"id", "name", "enName", "layer", "oneLiner", "subSegments", "domesticStatus", "techBarrier",
                    "vcOpportunity", "upstreamIds", "downstreamIds", "crossLinks", "physicsBottleneck", "techRoutes",
                    "companies", "localizationDetail", "vcThesis", "recentSignals", "lastUpdated"}
        ids = set()
        for item in m["tracks"]:
            tr = load(ROOT / item["file"])
            total += len(tr["nodes"])
            if item["id"] in ORIGINAL:
                self.assertEqual(len(tr["nodes"]), 10)
            if item["id"] in NEW:
                self.assertEqual(len(tr["nodes"]), NEW[item["id"]])
                layers = {n["layer"] for n in tr["nodes"]}
                self.assertEqual(layers, {"upstream", "midstream", "downstream"})
            for n in tr["nodes"]:
                self.assertTrue(required <= set(n), (n["id"], required - set(n)))
                self.assertNotIn(n["id"], ids)
                ids.add(n["id"])
        self.assertEqual(total, 81)

    def test_new_track_domestic_listed_exist_in_china_library(self):
        china_path = Path("/workspace/projects/tongshi-tube/data/china_hardtech.json")
        if not china_path.exists():
            self.skipTest("china_hardtech.json not local")
        names = {c["name"] for c in load(china_path)["companies"]}
        for t in NEW:
            tr = load(DATA / "tracks" / f"{t}.json")
            for n in tr["nodes"]:
                for c in n["companies"]["domesticListed"]:
                    self.assertIn(c, names, f"{n['id']}: {c}")

    def test_keywords_cover_all_nodes(self):
        k = load(DATA / "node_keywords.json")
        self.assertEqual(k["trackCount"], 8)
        self.assertEqual(k["nodeCount"], 81)
        for n in k["nodes"]:
            if n["trackId"] in NEW:
                self.assertNotIn("结构", n["keywords"])
                self.assertNotIn("CAD", [x for x in n["keywords"] if x == "CAD" and n["nodeId"] != "sw-cad-cae"])


class TestEcosystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eco = load(DATA / "ecosystem_companies.json")
        cls.growth = load(DATA / "growth_state.json")

    def test_compact_rows_decode(self):
        fields = self.eco["fields"]
        self.assertEqual(fields[:3], ["code", "name", "board"])
        total = 0
        for nid, rows in self.eco["nodes"].items():
            for r in rows:
                self.assertEqual(len(r), len(fields))
                self.assertTrue(r[8].startswith("http"), r)
                total += 1
        self.assertEqual(total, self.eco["total"])
        self.assertGreater(total, 300)

    def test_curated_not_duplicated_in_ecosystem(self):
        linked = {l["code"] for l in self.eco["curatedLinks"]}
        eco_codes = {r[0] for rows in self.eco["nodes"].values() for r in rows}
        self.assertFalse(linked & eco_codes)
        self.assertGreater(len(self.eco["curatedLinks"]), 300)
        for l in self.eco["curatedLinks"]:
            self.assertTrue(l["url"].startswith("http"))

    def test_mapping_precision_samples(self):
        boards = self.eco["lookups"]["boards"]
        by_name = {}
        for nid, rows in self.eco["nodes"].items():
            for r in rows:
                by_name[r[1]] = nid
        # 医疗器械粗分类不应被整体塞进植入器械以外的错误节点；手术机器人节点不应混入工业机器人
        for name, nid in by_name.items():
            if nid == "med-surgical-robot":
                self.assertTrue(any(k in name for k in ("机器人", "天智航", "精锋", "真健康")), name)
        # 轨交/船舶不进入商业航天
        aero_nodes = {nid for nid in self.eco["nodes"] if nid.startswith("aero-")}
        china_path = Path("/workspace/projects/tongshi-tube/data/china_hardtech.json")
        if china_path.exists():
            excluded = {c["code"] for c in load(china_path)["companies"] if c["sector"] == "aero" and c["subseg"] in ge.AERO_EXCLUDE_SUBSEG}
            eco_codes = {r[0] for nid in aero_nodes for r in self.eco["nodes"][nid]}
            self.assertFalse(excluded & eco_codes)
        self.assertTrue(boards)

    def test_baseline_not_marked_new(self):
        baseline = self.growth["baselineDate"]
        for rows in self.eco["nodes"].values():
            for r in rows:
                if r[5] == baseline:
                    self.assertEqual(r[6], 0)

    def test_growth_state(self):
        g = self.growth
        self.assertEqual(g["totals"]["tracks"], 8)
        self.assertEqual(g["totals"]["nodes"], 81)
        self.assertTrue(g["growth_log"])
        self.assertLessEqual(len(g["growth_log"]), 30)
        for entry in g["growth_log"]:
            self.assertRegex(entry["at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
            self.assertEqual(entry["tz"], "UTC+8")
            for k in ("newCompanies", "newCninfo", "newSec"):
                self.assertIn(k, entry)
        self.assertEqual(len(g["trackStats"]), 8)
        self.assertEqual(len(g["nodeStats"]), 81)
        self.assertIn("unmapped_pool", g)
        self.assertGreater(g["unmapped_pool"]["total"], 0)


class TestFilings(unittest.TestCase):
    def test_source_types_and_dedup(self):
        u = load(DATA / "updates.json")
        sigs = u["signals"]
        urls = [ge.norm_url(s.get("sourceUrl", "")) for s in sigs]
        self.assertEqual(len(urls), len(set(urls)))
        types = {}
        for s in sigs:
            self.assertIn(s.get("sourceType"), {"巨潮PDF", "SEC", "RSS"})
            types[s["sourceType"]] = types.get(s["sourceType"], 0) + 1
        self.assertGreater(types.get("巨潮PDF", 0), 50)
        self.assertGreater(types.get("SEC", 0), 50)
        for s in sigs:
            if s["sourceType"] == "巨潮PDF":
                self.assertIn("cninfo.com.cn", s["sourceUrl"])
                self.assertNotIn("回购", s["title"])
            if s["sourceType"] == "SEC":
                self.assertIn("sec.gov", s["sourceUrl"])

    def test_sec_leaders_covered(self):
        feed = Path("/workspace/atlas-upgrade/feeds_remote.json")
        if not feed.exists():
            self.skipTest("remote feeds snapshot missing")
        f = load(feed)
        tickers = {c["ticker"] for c in f["macro_calendar"]["companies"]}
        self.assertEqual(len(tickers), 35)
        missing = tickers - set(ge.SEC_TICKER_NODE)
        self.assertFalse(missing, missing)
        cn = f["macro_calendar"]["cninfo_filings"]
        self.assertEqual(cn["company_count"], 51)


class TestBundle(unittest.TestCase):
    def test_bundle_integrity(self):
        txt = (DATA / "bundle.js").read_text(encoding="utf-8")
        b = json.loads(txt.split("=", 1)[1].strip().rstrip(";").strip())
        self.assertEqual(len(b["manifest"]["tracks"]), 8)
        self.assertEqual(len(b["tracks"]), 8)
        self.assertEqual(sum(len(t["nodes"]) for t in b["tracks"].values()), 81)
        self.assertIn("ecosystem", b)
        self.assertIn("growth", b)
        self.assertNotIn("firstSeen", b["growth"])
        self.assertEqual(b["ecosystem"]["total"], load(DATA / "ecosystem_companies.json")["total"])
        self.assertEqual(len(b["updates"]["signals"]), len(load(DATA / "updates.json")["signals"]))

    def test_scripts_are_stdlib_only(self):
        for name in ("growth_engine.py", "sync_from_tongshi.py", "sync_bundle.py", "ingest_update.py", "signal_rules.py", "build_api.py", "backfill_signal_types.py"):
            src = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            for bad in ("import requests", "openai", "qcc", "企查查api"):
                self.assertNotIn(bad, src.lower() if bad != "企查查api" else src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

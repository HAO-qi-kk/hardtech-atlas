#!/usr/bin/env python3
"""MCP 查询逻辑测试：只读本地 data/，不访问网络。"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("atlas_mcp_query", ROOT / "mcp" / "query.py")
query = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(query)


class TestMcpQuery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = query.AtlasStore(root=ROOT)

    def test_list_tracks(self):
        data = self.store.list_tracks()
        self.assertEqual(data["count"], 8)
        ids = [t["id"] for t in data["tracks"]]
        self.assertIn("ai-server-packaging", ids)
        self.assertEqual(sum(t["nodeCount"] for t in data["tracks"]), 81)

    def test_get_track_and_node(self):
        tr = self.store.get_track("liquid-cooling-optics")
        self.assertEqual(tr["id"], "liquid-cooling-optics")
        self.assertGreaterEqual(tr["nodeCount"], 10)
        node = self.store.get_node("ai-hbm")
        self.assertEqual(node["node"]["id"], "ai-hbm")
        self.assertIn("signals", node)
        missing = self.store.get_track("not-a-track")
        self.assertIn("error", missing)

    def test_search_companies(self):
        hits = self.store.search_companies("中芯国际")
        self.assertGreaterEqual(hits["count"], 1)
        tracked = self.store.search_companies("中芯国际", track_id="semi-equipment-parts")
        self.assertGreaterEqual(tracked["count"], 1)
        empty = self.store.search_companies("中芯国际", track_id="medtech-biotech")
        self.assertEqual(empty["count"], 0)

    def test_get_signals_filters(self):
        latest = self.store.get_signals(limit=5)
        self.assertLessEqual(latest["count"], 5)
        self.assertGreater(latest["total_matched"], 0)
        by_node = self.store.get_signals(node_id="ai-hbm", limit=20)
        for s in by_node["signals"]:
            self.assertEqual(s["nodeId"], "ai-hbm")
        typed = self.store.get_signals(signal_type="funding", limit=20)
        for s in typed["signals"]:
            self.assertEqual(s.get("signal_type"), "funding")
        window = self.store.get_signals(since="2026-12-01", until="2026-12-31", limit=10)
        for s in window["signals"]:
            self.assertGreaterEqual(s["date"], "2026-12-01")
            self.assertLessEqual(s["date"], "2026-12-31")

    def test_search(self):
        res = self.store.search("HBM")
        self.assertTrue(res["nodes"] or res["signals"] or res["companies"])
        empty = self.store.search("")
        self.assertEqual(empty["nodes"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
